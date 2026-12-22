"""Exercise the worker with real DB transactions and a simulated Kafka client."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock
from uuid import uuid4

from django.contrib.auth.models import User
from django.db import connections, transaction
from django.test import TransactionTestCase, override_settings

from teaching.models import Case, CommandReceipt, RejectedMessage
from . import draft_queue as queue
from .models import PracticeAttempt
from .services import start_attempt
from .views import practice_forms, vouchers_from


def message(event, offset, partition=0, topic=None):
    msg = Mock()
    msg.error.return_value = None
    msg.topic.return_value = topic or queue.topic()
    msg.partition.return_value = partition
    msg.offset.return_value = offset
    msg.key.return_value = str(event.get("pk", event.get("attempt"))).encode()
    msg.value.return_value = queue.encode(event)
    return msg


def consumer_for(*messages):
    consumer = Mock()
    consumer.consume.return_value = list(messages)
    consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
    return consumer


@override_settings(DRAFT_KAFKA_NAMESPACE="a504_test")
class KafkaReliabilityTests(TransactionTestCase):
    def setUp(self):
        self.student = User.objects.create_user("a504_student")
        case, _ = Case.objects.get_or_create(code="A01", version=1, defaults={
            "title": "A01", "instructions": "", "mode": Case.Mode.INDIVIDUAL,
        })
        self.attempt = start_attempt(self.student, case)

    def command(self, revision=0, memo="first"):
        forms = practice_forms({"A01-01-memo": memo}, {}, submitting=False)
        self.assertTrue(all(form.is_valid() for _, form in forms))
        return dict(schema=2, command=str(uuid4()), actor=self.student.pk,
                    kind="practice", pk=self.attempt.pk, action="save",
                    data=dict(revision=revision, vouchers=vouchers_from(forms)))

    def assert_revision(self, revision, memo=None):
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, revision)
        if memo is not None:
            self.assertEqual(self.attempt.vouchers["A01-01"]["memo"], memo)

    def test_exact_offsets_across_topics_and_partitions(self):
        first = self.command()
        second = self.command(1, "second")
        consumer = consumer_for(message(first, 5), message(second, 9),
                                message(second, 60, partition=1),
                                message({"schema": 99}, 71, topic=queue.task_topic()))
        self.assertEqual(queue.consume_batch(consumer), 4)
        args = consumer.commit.call_args.kwargs
        self.assertFalse(args["asynchronous"])
        self.assertEqual({(p.topic, p.partition, p.offset) for p in args["offsets"]}, {
            (queue.topic(), 0, 10), (queue.topic(), 1, 61), (queue.task_topic(), 0, 72),
        })
        self.assert_revision(2, "second")
        self.assertEqual(CommandReceipt.objects.count(), 2)
        self.assertEqual(RejectedMessage.objects.count(), 1)

    def test_lost_commit_ack_then_replay(self):
        event = self.command()
        consumer = consumer_for(message(event, 100))

        def independently_read():
            try:
                return (PracticeAttempt.objects.get(pk=self.attempt.pk).revision,
                        CommandReceipt.objects.filter(command_id=event["command"]).count())
            finally:
                connections.close_all()

        def lost_ack(**kwargs):
            with ThreadPoolExecutor(1) as pool:
                self.assertEqual(pool.submit(independently_read).result(timeout=10), (1, 1))
            raise RuntimeError("offset acknowledgement lost")

        consumer.commit.side_effect = lost_ack
        with self.assertRaisesRegex(RuntimeError, "acknowledgement lost"):
            queue.consume_batch(consumer)
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        self.assertEqual(queue.consume_batch(consumer), 1)
        self.assert_revision(1, "first")
        self.assertEqual(CommandReceipt.objects.count(), 1)

    def test_partial_offset_ack_then_replay(self):
        event = self.command()
        consumer = consumer_for(message(event, 3), message(event, 8, partition=1))
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"][:1]
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            queue.consume_batch(consumer)
        self.assert_revision(1)
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        queue.consume_batch(consumer)
        self.assert_revision(1)
        self.assertEqual(CommandReceipt.objects.count(), 1)

    def test_nested_transaction_rejected_before_poll(self):
        consumer = consumer_for(message(self.command(), 1))
        with transaction.atomic():
            with self.assertRaisesRegex(RuntimeError, "outermost"):
                queue.consume_batch(consumer)
        consumer.consume.assert_not_called()
        consumer.commit.assert_not_called()
        self.assert_revision(0)

    def test_uuid_collision_is_quarantined(self):
        event = self.command()
        changed = deepcopy(event)
        changed["data"]["vouchers"]["A01-01"]["memo"] = "forged"
        foreign = dict(event, actor=User.objects.create_user("other_a504").pk)
        consumer = consumer_for(message(event, 1), message(event, 2),
                                message(changed, 3), message(foreign, 4))
        queue.consume_batch(consumer)
        self.assert_revision(1, "first")
        self.assertEqual(CommandReceipt.objects.get().payload_fingerprint, queue.fingerprint(event))
        self.assertEqual(RejectedMessage.objects.count(), 2)

    def test_legacy_receipt_keeps_original_actor_deduplication(self):
        event = self.command()
        CommandReceipt.objects.create(command_id=event["command"], actor_id=self.student.pk)
        foreign = dict(event, actor=User.objects.create_user("other_a504").pk)
        queue.consume_batch(consumer_for(message(event, 1), message(foreign, 2)))
        self.assert_revision(0)
        self.assertEqual(CommandReceipt.objects.get().payload_fingerprint, "")
        self.assertEqual(RejectedMessage.objects.count(), 1)

    def test_future_and_stale_revisions_cannot_overwrite(self):
        future = self.command(1, "future")
        first = self.command(0, "first")
        stale = self.command(0, "stale")
        queue.consume_batch(consumer_for(message(future, 1), message(first, 2), message(stale, 3)))
        self.assert_revision(1, "first")
        self.assertTrue(CommandReceipt.objects.get(command_id=future["command"]).error)
        self.assertTrue(CommandReceipt.objects.get(command_id=stale["command"]).error)
        queue.consume_batch(consumer_for(message(self.command(1, "retry"), 4)))
        self.assert_revision(2, "retry")

    def test_poison_message_is_durable_and_idempotent(self):
        event = self.command()
        bad = self.command()
        bad["data"]["vouchers"] = {"A01-01": {"memo": []}}
        consumer = consumer_for(message(bad, 4), message(event, 5))
        for _ in range(2):
            queue.consume_batch(consumer)
        self.assert_revision(1)
        self.assertEqual(RejectedMessage.objects.count(), 1)
        self.assertEqual(CommandReceipt.objects.count(), 1)

    def test_invalid_identity_is_quarantined_before_receipt_insert(self):
        invalid = [dict(self.command(), actor=-1), dict(self.command(), actor=2**64),
                   dict(self.command(), pk=0), self.command(-1)]
        records = [message(event, offset) for offset, event in enumerate(invalid)]
        queue.consume_batch(consumer_for(*records, message(self.command(), 4)))
        self.assert_revision(1)
        self.assertEqual(RejectedMessage.objects.count(), 4)
        self.assertEqual(CommandReceipt.objects.count(), 1)

    def test_reverse_partition_offsets_never_acknowledge(self):
        event = self.command()
        consumer = consumer_for(message(event, 5), message(event, 4))
        with self.assertRaisesRegex(RuntimeError, "reverse order"):
            queue.consume_batch(consumer)
        consumer.commit.assert_not_called()
        self.assert_revision(0)

    def test_mismatched_offset_ack_is_not_success(self):
        from confluent_kafka import TopicPartition
        consumer = consumer_for(message(self.command(), 10))
        consumer.commit.side_effect = lambda **kwargs: [TopicPartition(queue.topic(), 0, 12)]
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            queue.consume_batch(consumer)
        self.assert_revision(1)
