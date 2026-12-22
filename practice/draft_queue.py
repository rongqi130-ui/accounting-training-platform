"""Versioned draft events. An acknowledgement only means Kafka accepted the event."""
import hashlib
import json
import threading
import time
from functools import lru_cache

from django.conf import settings
from django.core import signing
from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections, transaction

from basic_accounting.forms import voucher_forms
from .services import save_queued_draft

SALT = "practice.draft.v1"
_producer_init_lock = threading.Lock()


def topic():
    namespace = settings.DRAFT_KAFKA_NAMESPACE
    if not namespace or not namespace.replace("_", "").isalnum() or not namespace.isascii():
        raise ImproperlyConfigured("Set a distinct ACCOUNTING_KAFKA_NAMESPACE per database.")
    return f"accounting.{namespace}.practice.draft.v1"


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def fingerprint(vouchers):
    return hashlib.sha256(encode(vouchers)).hexdigest()


def event_for(attempt, revision, vouchers):
    return dict(schema=1, attempt=attempt.pk, student=attempt.student_id,
                revision=revision, vouchers=vouchers)


def ticket(event):
    return signing.dumps([event["student"], event["attempt"], event["revision"],
                          fingerprint(event["vouchers"])], salt=SALT)


def status(attempt, token):
    owner, pk, rev, digest = signing.loads(token, salt=SALT, max_age=600)
    if (owner, pk) != (attempt.student_id, attempt.pk):
        raise signing.BadSignature()
    if attempt.completed_at is not None:
        return "completed"
    if attempt.revision == rev:
        return "queued"
    if attempt.revision == rev + 1 and fingerprint(attempt.vouchers) == digest:
        return "saved"
    return "conflict"


@lru_cache(maxsize=1)
def _cached_producer(servers):
    from confluent_kafka import Producer
    return Producer({"bootstrap.servers": servers, "enable.idempotence": True,
                     "acks": "all", "message.timeout.ms": 6500, "linger.ms": 5})


def producer(servers):
    # lru_cache protects its cache, but concurrent cold misses may invoke the
    # wrapped function more than once. Serialize only lookup/initialization,
    # never produce/poll or the per-request delivery wait.
    with _producer_init_lock:
        return _cached_producer(servers)


def publish(event, *, destination=None, key=None):
    finished = threading.Event()
    errors = []

    def delivered(error, message):
        if error is not None:
            errors.append(str(error))
        finished.set()

    client = producer(settings.DRAFT_KAFKA_SERVERS)
    client.produce(destination or topic(), key=key or str(event["attempt"]).encode(), value=encode(event), on_delivery=delivered)
    deadline = time.monotonic() + 8
    while not finished.is_set():
        if time.monotonic() >= deadline:
            raise TimeoutError("Kafka delivery unconfirmed")
        client.poll(0.1)
    if errors:
        raise RuntimeError(errors[0])


def task_topic():
    return f"accounting.{settings.DRAFT_KAFKA_NAMESPACE}.teaching.task.v1"


class InvalidEvent(ValueError):
    """Only proven input errors may advance the offset via quarantine."""


def voucher_fields(vouchers):
    if not isinstance(vouchers, dict) or not all(
        isinstance(row, dict) and all(value is None or isinstance(value, str) for value in row.values())
        for row in vouchers.values()
    ):
        raise InvalidEvent("Malformed voucher rows")
    return {f"{code}-{key}": value for code, row in vouchers.items() for key, value in row.items()}


def apply_message(message):
    try:
        data = json.loads(message.value())
    except (ValueError, TypeError, RecursionError) as exc:
        raise InvalidEvent("Malformed JSON") from exc
    if not isinstance(data, dict) or type(data.get("schema")) is not int:
        raise InvalidEvent("Invalid envelope")
    if data["schema"] == 2:
        from teaching.commands_queue import apply_command
        return apply_command(message, data)
    if message.topic() == task_topic():
        from teaching.task_queue import apply_task
        return apply_task(message, data)
    if data["schema"] != 1 or message.topic() != topic():
        raise InvalidEvent("Unsupported draft schema")
    for field in ("student", "attempt", "revision"):
        if type(data.get(field)) is not int or data[field] < 0:
            raise InvalidEvent("Invalid draft identity")
    if message.key() != str(data["attempt"]).encode():
        raise InvalidEvent("Unexpected draft key")
    vouchers = data.get("vouchers")
    fields = voucher_fields(vouchers)
    forms = voucher_forms(fields, {}, submitting=False)
    if not all(form.is_valid() for _, form in forms) or vouchers != {
        source.code: form.voucher() for source, form in forms
    }:
        raise InvalidEvent("Invalid voucher data")
    # Superseded, completed or removed drafts never replace a newer version.
    # A successful conditional update needs no read-back of the attempt.
    return save_queued_draft(data["attempt"], data["student"], vouchers, data["revision"])


def batch_offsets(messages):
    """Only acknowledge offsets actually delivered and processed in this batch."""
    from confluent_kafka import TopicPartition

    next_offsets = {}
    for message in messages:
        if message.error():
            raise RuntimeError(str(message.error()))
        name, partition, offset = message.topic(), message.partition(), message.offset()
        if (not isinstance(name, str) or type(partition) is not int or partition < 0
                or type(offset) is not int or offset < 0):
            raise RuntimeError("Invalid Kafka delivery position")
        key = (name, partition)
        if key in next_offsets and offset + 1 < next_offsets[key]:
            raise RuntimeError("Kafka partition offsets arrived in reverse order")
        next_offsets[key] = offset + 1
    return [TopicPartition(name, partition, offset) for (name, partition), offset in sorted(next_offsets.items())]


def commit_batch(consumer, offsets):
    # Never commit unrelated cached consumer positions (e.g. after a group
    # rebalance). Synchronous results must confirm every requested partition.
    confirmed = consumer.commit(offsets=offsets, asynchronous=False)
    expected = {(p.topic, p.partition, p.offset) for p in offsets}
    if (confirmed is None or len(confirmed) != len(offsets) or any(p.error for p in confirmed)
            or {(p.topic, p.partition, p.offset) for p in confirmed} != expected):
        raise RuntimeError("Kafka offset commit failed or was incomplete")


def consume_batch(consumer):
    if transaction.get_connection().in_atomic_block:
        raise RuntimeError("Kafka batch must own the outermost database transaction")
    messages = consumer.consume(num_messages=50, timeout=0.5)
    # A worker has no Django request_finished signal. Also check expired
    # persistent connections on idle polls, not just when messages arrive.
    close_old_connections()
    if not messages:
        return 0
    offsets = batch_offsets(messages)
    try:
        # A caller's outer transaction must not defer the actual DB commit
        # until after the broker has acknowledged offsets.
        with transaction.atomic(durable=True):
            for message in messages:
                try:
                    with transaction.atomic():
                        apply_message(message)
                except InvalidEvent as exc:
                    # Quarantine malformed records with their original bytes for inspection.
                    # If the quarantine write fails, leave the entire batch uncommitted.
                    from teaching.models import RejectedMessage
                    source = f"{message.topic()}:{message.partition()}:{message.offset()}"
                    RejectedMessage.objects.get_or_create(source=source, defaults={
                        "message_key": message.key(), "payload": message.value(),
                        "reason": str(exc)[:100],
                    })
    finally:
        # Release expired/unusable connections only after the transaction
        # exits (commit or rollback), before waiting on a broker acknowledgement.
        close_old_connections()
    commit_batch(consumer, offsets)
    return len(messages)
