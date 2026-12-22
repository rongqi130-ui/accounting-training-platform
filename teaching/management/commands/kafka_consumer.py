import time
import signal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections

from practice.draft_queue import consume_batch, task_topic, topic


def probe(config, name):
    """Read back the exact acknowledged offset on a separate, non-business topic."""
    from confluent_kafka import Consumer, Producer, TopicPartition

    nonce = uuid4().bytes
    delivery = []
    sender = Producer({**config, "acks": "all", "message.timeout.ms": 8000})
    sender.produce(name, key=b"probe", value=nonce,
                   on_delivery=lambda error, msg: delivery.append((error, msg)))
    if sender.flush(10) or not delivery or delivery[0][0] is not None:
        raise CommandError("Kafka test delivery not confirmed.")
    message = delivery[0][1]
    receiver = Consumer({**config, "group.id": name, "enable.auto.commit": False})
    try:
        receiver.assign([TopicPartition(name, message.partition(), message.offset())])
        record = receiver.poll(10)
        if record is None or record.error() or record.value() != nonce:
            raise CommandError("Kafka read-back did not match test delivery.")
    finally:
        receiver.close()


def ensure_topic(admin, name):
    from confluent_kafka import KafkaError, KafkaException
    from confluent_kafka.admin import NewTopic

    try:
        admin.create_topics([NewTopic(name, num_partitions=1, replication_factor=1)],
                            request_timeout=10)[name].result(timeout=12)
    except KafkaException as exc:
        if exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
            raise
    # Creation can be acknowledged before partition leaders are visible.
    deadline = time.monotonic() + 10
    while (remaining := deadline - time.monotonic()) > 0:
        meta = admin.list_topics(topic=name, timeout=remaining).topics.get(name)
        if meta and not meta.error and meta.partitions and all(
            not p.error and p.leader >= 0 for p in meta.partitions.values()
        ):
            return
        time.sleep(0.2)
    raise CommandError(f"Topic unavailable: {name}")


class Command(BaseCommand):
    help = "Consume practice drafts after verifying the Kafka topic."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Verify topic and probe delivery on a separate topic.")
        parser.add_argument("--stop-file", type=Path, help="Stop after the current batch finishes.")
        parser.add_argument("--ready-file", type=Path, help="Signal successful assignment and batch processing.")

    def handle(self, *args, **options):
        if not settings.DRAFT_KAFKA_ENABLED:
            raise CommandError("ACCOUNTING_DRAFT_KAFKA=1 is required.")
        try:
            from confluent_kafka import Consumer, KafkaException
            from confluent_kafka.admin import AdminClient
        except ImportError as exc:
            raise CommandError("Install requirements-kafka.txt first.") from exc
        name = topic()
        config = {"bootstrap.servers": settings.DRAFT_KAFKA_SERVERS}
        admin = AdminClient(config)
        ensure_topic(admin, name)
        ensure_topic(admin, task_topic())
        self.stdout.write(f"Kafka topic ready: {name}")
        if options["check"]:
            ensure_topic(admin, name + ".probe")
            probe(config, name + ".probe")
            self.stdout.write("Kafka produce and read-back OK.")
            return
        stopping = False
        stop_file = options.get("stop_file")
        ready_file = options.get("ready_file")

        def should_stop():
            return stopping or (stop_file is not None and stop_file.exists())

        def stop(*_):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, stop)
        failures = 0
        while not should_stop():
            consumer = Consumer({**config, "group.id": name + ".writer", "enable.auto.commit": False,
                                 "enable.auto.offset.store": False,
                                 "auto.offset.reset": "earliest", "allow.auto.create.topics": False})
            try:
                consumer.subscribe([name, task_topic()])
                while not should_stop():
                    if consume_batch(consumer):
                        failures = 0
                    if ready_file is not None and consumer.assignment():
                        ready_file.touch()
                        ready_file = None
            except KeyboardInterrupt:
                return
            except (OperationalError, KafkaException, RuntimeError, TypeError, ValueError, KeyError, AttributeError) as exc:
                failures += 1
                if failures > 5:
                    raise CommandError("Consumer stopped. Uncommitted messages remain in Kafka.") from exc
                self.stderr.write(f"Retrying uncommitted batch ({failures}/5): {type(exc).__name__}")
            finally:
                consumer.close()
                close_old_connections()
            deadline = time.monotonic() + min(2 ** failures, 15)
            while not should_stop() and time.monotonic() < deadline:
                time.sleep(min(0.25, max(0, deadline - time.monotonic())))
