"""Deterministic local concurrency checks; never create an actual Kafka client."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import threading
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from . import draft_queue as queue


@override_settings(DRAFT_KAFKA_NAMESPACE="test_thread_probe", DRAFT_KAFKA_SERVERS="unused")
class QueueConcurrencyTests(SimpleTestCase):
    def test_cold_start_creates_one_producer_per_process(self):
        workers = 8
        start = threading.Barrier(workers + 1)
        first_entered, release = threading.Event(), threading.Event()
        all_arrived = threading.Event()
        arrivals = 0
        instance = object()

        class ObservedLock:
            gate = threading.Lock()
            counter_lock = threading.Lock()

            def __enter__(self):
                nonlocal arrivals
                with self.counter_lock:
                    arrivals += 1
                    if arrivals == workers:
                        all_arrived.set()
                self.gate.acquire()

            def __exit__(self, *exc):
                self.gate.release()

        def construct(*args):
            first_entered.set()
            if not release.wait(5):
                raise TimeoutError("test constructor did not release")
            return instance

        queue._cached_producer.cache_clear()
        self.addCleanup(queue._cached_producer.cache_clear)
        with patch("confluent_kafka.Producer", side_effect=construct) as factory, patch.object(
            queue, "_producer_init_lock", ObservedLock()
        ):
            def work():
                start.wait(5)
                return queue.producer("unused")

            with ThreadPoolExecutor(workers) as pool:
                futures = [pool.submit(work) for _ in range(workers)]
                start.wait(5)
                try:
                    self.assertTrue(first_entered.wait(5))
                    self.assertTrue(all_arrived.wait(5))
                    # The cache miss remains open while other callers contend.
                    self.assertEqual(factory.call_count, 1)
                finally:
                    release.set()
                self.assertTrue(all(f.result(timeout=5) is instance for f in futures))
            factory.assert_called_once()

    def test_cross_thread_delivery_callbacks_do_not_mix_acknowledgements(self):
        workers = 8
        submitted = threading.Barrier(workers)
        pending = []
        lock = threading.Lock()

        class FakeProducer:
            def produce(self, topic, *, key, value, on_delivery):
                with lock:
                    pending.append((int(key), on_delivery))
                submitted.wait(5)

            def poll(self, timeout):
                with lock:
                    item = pending.pop() if pending else None
                if item:
                    number, callback = item
                    callback(f"failed-{number}" if number % 2 else None, None)

        def work(number):
            try:
                queue.publish({"attempt": number})
                return "accepted"
            except RuntimeError as exc:
                return str(exc)

        with patch.object(queue, "producer", return_value=FakeProducer()):
            with ThreadPoolExecutor(workers) as pool:
                outcomes = list(pool.map(work, range(workers)))
        self.assertEqual(outcomes, [f"failed-{n}" if n % 2 else "accepted" for n in range(workers)])
        self.assertFalse(pending)

    def test_idle_poll_checks_connection_age_without_offset_commit(self):
        consumer = Mock()
        consumer.consume.return_value = []
        with patch.object(queue, "close_old_connections") as cleanup:
            self.assertEqual(queue.consume_batch(consumer), 0)
        cleanup.assert_called_once_with()
        consumer.commit.assert_not_called()

    def test_cleanup_after_transaction_exit_before_offset_commit(self):
        for fails in (False, True):
            with self.subTest(fails=fails):
                events = []
                depth = 0

                @contextmanager
                def atomic(**kwargs):
                    nonlocal depth
                    depth += 1
                    try:
                        yield
                    finally:
                        depth -= 1
                        if depth == 0:
                            events.append("transaction-exited")

                def cleanup():
                    self.assertEqual(depth, 0)
                    events.append("cleanup")

                consumer = Mock()
                message = Mock()
                message.error.return_value = None
                message.topic.return_value = queue.topic()
                message.partition.return_value = 0
                message.offset.return_value = 0
                consumer.consume.return_value = [message]
                consumer.commit.side_effect = lambda **kwargs: events.append("offset") or kwargs["offsets"]
                with patch.object(queue.transaction, "atomic", side_effect=atomic), patch.object(
                    queue, "close_old_connections", side_effect=cleanup
                ), patch.object(queue, "apply_message", side_effect=RuntimeError("test") if fails else None):
                    if fails:
                        with self.assertRaisesRegex(RuntimeError, "test"):
                            queue.consume_batch(consumer)
                    else:
                        self.assertEqual(queue.consume_batch(consumer), 1)
                self.assertEqual(events, ["cleanup", "transaction-exited", "cleanup"] +
                                 ([] if fails else ["offset"]))
