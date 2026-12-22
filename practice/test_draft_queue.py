from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.db import OperationalError
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from teaching.models import Case
from . import draft_queue as queue
from .services import save_attempt, start_attempt


def record(event, offset=0):
    message = Mock()
    message.error.return_value = None
    message.key.return_value = str(event["attempt"]).encode()
    message.value.return_value = queue.encode(event)
    message.topic.return_value = queue.topic()
    message.partition.return_value = 0
    message.offset.return_value = offset
    return message


@override_settings(DRAFT_KAFKA_ENABLED=True, DRAFT_KAFKA_NAMESPACE="test_database")
class DraftQueueTests(TransactionTestCase):
    def setUp(self):
        self.student = User.objects.create_user("test_queue")
        self.client.force_login(self.student)
        case, _ = Case.objects.get_or_create(code="A01", version=1, defaults={
            "title": "A01", "instructions": "", "mode": Case.Mode.INDIVIDUAL,
        })
        self.attempt = start_attempt(self.student, case)
        self.save = reverse("practice:autosave", args=[self.attempt.pk])
        self.poll = reverse("practice:autosave_status", args=[self.attempt.pk])
        self.fields = {"revision": 0, "A01-01-memo": "办公用品", "A01-01-debit_amount": "12.5"}

    def enqueue(self):
        with patch.object(queue, "publish") as publisher:
            response = self.client.post(self.save, self.fields)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["status"], "queued")
        return publisher.call_args.args[0], {"ticket": response.json()["ticket"]}

    def test_delivery_is_not_save(self):
        event, ticket = self.enqueue()
        self.assertEqual(self.client.post(self.poll, ticket).status_code, 202)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 0)
        self.assertTrue(queue.apply_message(record(event)))
        self.assertTrue(queue.apply_message(record(event)))
        self.assertEqual(self.client.post(self.poll, ticket).json(), {"status": "saved", "revision": 1})
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.vouchers["A01-01"]["debit_amount"], "12.50")
        with patch.object(queue, "publish") as publisher:
            self.assertEqual(self.client.post(self.save, {**self.fields, "replay": "1"}).json()["status"], "saved")
            publisher.assert_not_called()

    def test_stale_delivery(self):
        event, ticket = self.enqueue()
        save_attempt(self.attempt.pk, self.student, {"new": {}}, 0, submit=False)
        self.assertFalse(queue.apply_message(record(event)))
        self.assertEqual(self.client.post(self.poll, ticket).json()["status"], "conflict")
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.vouchers, {"new": {}})

    def test_delivery_error(self):
        with patch.object(queue, "publish", side_effect=TimeoutError), self.assertLogs("practice.views"):
            self.assertEqual(self.client.post(self.save, self.fields).status_code, 503)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 0)

    def test_visibility(self):
        _, ticket = self.enqueue()
        self.assertEqual(self.client.post(self.poll, {"ticket": "xxx"}).status_code, 400)
        self.client.force_login(User.objects.create_user("other_queue"))
        self.assertEqual(self.client.post(self.poll, ticket).status_code, 404)

    @patch("practice.draft_queue.close_old_connections")
    def test_batch_rollback_and_replay(self, close):
        event, _ = self.enqueue()
        consumer = Mock()
        consumer.consume.return_value = [record(event), record(event)]
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        with patch.object(queue, "apply_message") as handler:
            def apply(message):
                if handler.call_count == 2:
                    raise OperationalError("busy")
                return save_attempt(self.attempt.pk, self.student, event["vouchers"], 0, submit=False)
            handler.side_effect = apply
            with self.assertRaises(OperationalError):
                queue.consume_batch(consumer)
        consumer.commit.assert_not_called()
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 0)
        consumer.commit.side_effect = RuntimeError("lost offset")
        with self.assertRaises(RuntimeError):
            queue.consume_batch(consumer)
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        self.assertEqual(queue.consume_batch(consumer), 2)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 1)
        self.assertFalse(consumer.commit.call_args.kwargs["asynchronous"])
        self.assertEqual(consumer.commit.call_args.kwargs["offsets"][0].offset, 1)

    def test_ack_and_partition_key(self):
        event, _ = self.enqueue()
        with patch.object(queue, "producer") as factory:
            client = factory.return_value
            client.poll.side_effect = lambda _: client.produce.call_args.kwargs["on_delivery"](None, None)
            queue.publish(event)
            self.assertEqual(client.produce.call_args.args[0], "accounting.test_database.practice.draft.v1")
            self.assertEqual(client.produce.call_args.kwargs["key"], str(self.attempt.pk).encode())

    @patch("practice.draft_queue.close_old_connections")
    def test_bad_record_isolated_and_replayed_once(self, close):
        from teaching.models import RejectedMessage
        event, ticket = self.enqueue()
        bad = record(event)
        bad.value.return_value = b"bad-json"
        bad.topic.return_value = queue.topic()
        bad.partition.return_value = 0
        bad.offset.return_value = 33
        consumer = Mock()
        consumer.consume.return_value = [bad, record(event, 34)]
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        for _ in range(2):
            self.assertEqual(queue.consume_batch(consumer), 2)
        self.assertEqual(RejectedMessage.objects.get().payload, b"bad-json")
        self.assertEqual(self.client.post(self.poll, ticket).status_code, 200)

    def test_manual_save_replay_conflict_and_receipt_owner(self):
        from teaching.models import CommandReceipt
        url = reverse("practice:edit", args=[self.attempt.pk])
        poll = reverse("command_receipt")
        with patch.object(queue, "publish") as publisher:
            first, second = [self.client.post(url, dict(self.fields, action="save")) for _ in range(2)]
        self.assertEqual(first.status_code, 202)
        ticket = {"ticket": first.context["queue_ticket"]}
        self.assertEqual(self.client.post(poll, ticket).status_code, 202)
        messages = []
        for call in publisher.call_args_list:
            item = Mock()
            item.topic.return_value = call.kwargs["destination"]
            item.key.return_value = call.kwargs["key"]
            item.value.return_value = queue.encode(call.args[0])
            messages.append(item)
        self.assertTrue(queue.apply_message(messages[0]))
        self.assertFalse(queue.apply_message(messages[0]))
        self.assertFalse(queue.apply_message(messages[1]))
        self.assertEqual(CommandReceipt.objects.count(), 2)
        self.assertEqual(self.client.post(poll, ticket).status_code, 200)
        self.assertEqual(self.client.post(poll, {"ticket": second.context["queue_ticket"]}).status_code, 409)
        self.client.force_login(User.objects.create_user("foreign_receipt"))
        self.assertEqual(self.client.post(poll, ticket).status_code, 400)

    @patch("practice.draft_queue.close_old_connections")
    def test_internal_errors_never_acknowledge_valid_commands(self, close):
        from teaching.models import CommandReceipt, RejectedMessage
        with patch.object(queue, "publish") as publisher:
            response = self.client.post(reverse("practice:edit", args=[self.attempt.pk]),
                                        dict(self.fields, action="save"))
        self.assertEqual(response.status_code, 202)
        event = publisher.call_args.args[0]
        msg = Mock()
        msg.topic.return_value = queue.topic()
        msg.key.return_value = publisher.call_args.kwargs["key"]
        msg.value.return_value = queue.encode(event)
        msg.error.return_value = None
        msg.partition.return_value = 0
        msg.offset.return_value = 0
        consumer = Mock()
        consumer.consume.return_value = [msg]
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        for error in (TypeError, KeyError, ValueError, AttributeError):
            with self.subTest(error=error), patch("teaching.commands_queue.execute", side_effect=error("internal")):
                with self.assertRaises(error):
                    queue.consume_batch(consumer)
                consumer.commit.assert_not_called()
                self.assertFalse(CommandReceipt.objects.exists())
                self.assertFalse(RejectedMessage.objects.exists())
        self.assertEqual(queue.consume_batch(consumer), 1)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.revision, 1)
        consumer.commit.assert_called_once()
        self.assertFalse(consumer.commit.call_args.kwargs["asynchronous"])
        self.assertEqual(consumer.commit.call_args.kwargs["offsets"][0].offset, 1)

    @patch("practice.draft_queue.close_old_connections")
    def test_invalid_shapes_are_quarantined_without_stalling_next_draft(self, close):
        from teaching.models import RejectedMessage
        event, ticket = self.enqueue()
        invalid = [dict(event, vouchers={"row": None}), {"schema": 2}, {"schema": 1, "task": 1}]
        messages = []
        for offset, obj in enumerate(invalid):
            item = record(event)
            item.value.return_value = queue.encode(obj)
            item.topic.return_value = queue.task_topic() if "task" in obj else queue.topic()
            item.partition.return_value = 0
            item.offset.return_value = offset
            messages.append(item)
        consumer = Mock()
        consumer.consume.return_value = messages + [record(event, 3)]
        consumer.commit.side_effect = lambda **kwargs: kwargs["offsets"]
        self.assertEqual(queue.consume_batch(consumer), 4)
        self.assertEqual(RejectedMessage.objects.count(), 3)
        self.assertEqual(self.client.post(self.poll, ticket).status_code, 200)
