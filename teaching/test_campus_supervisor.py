import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

from platform_config.campus_drain import DrainGate
from tools import campus_supervisor as service


class CampusDrainTests(TestCase):
    def test_waits_for_stream_and_refuses_new_work(self):
        response = Mock()
        gate = DrainGate(lambda environ, start: iter([b"a", b"b"]))
        stream = gate({}, response)
        self.assertEqual(next(stream), b"a")
        self.assertFalse(gate.drain(0))
        denied = gate({}, response)
        self.assertIn(b"stopping", b"".join(denied))
        self.assertEqual(response.call_args.args[0], "503 Service Unavailable")
        self.assertEqual(list(stream), [b"b"])
        self.assertTrue(gate.drain(0))

    def test_closed_stream_releases_admission(self):
        response = Mock()
        gate = DrainGate(lambda environ, start: iter([b"a"]))
        stream = gate({}, response)
        stream.close()
        stream.close()
        self.assertTrue(gate.drain(0))
        self.assertEqual(gate.active, 0)

    def test_application_exception_releases_admission(self):
        gate = DrainGate(Mock(side_effect=RuntimeError("test")))
        with self.assertRaises(RuntimeError):
            gate({}, Mock())
        self.assertTrue(gate.drain(0))


class CampusSupervisorTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.run = self.root / ("a" * 32)
        self.run.mkdir()
        patcher = patch.object(service, "CONTROL", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Unit tests never depend on the machine's actual service listeners.
        ports = patch.object(service, "port_ready", return_value=False)
        ports.start()
        self.addCleanup(ports.stop)
        self.supervisor = service.Supervisor(SimpleNamespace(
            demo=True, address="127.0.0.1:8123", kafka_data="recovery", threads=4,
        ), self.run)
        self.events = []

    def child(self, name, exit_code=None):
        child = Mock()
        child.process.pid = len(self.supervisor.children) + 1
        child.process.stdin = io.BytesIO()
        child.poll.return_value = exit_code

        def wait(timeout):
            self.events.append(name)
            code = child.poll.return_value
            child.poll.return_value = 0 if code is None else code
            return child.poll.return_value

        child.wait.side_effect = wait
        self.supervisor.children[name] = child
        return child

    def test_multi_process_layout_requires_nginx(self):
        with self.assertRaises(RuntimeError):
            service.Supervisor(SimpleNamespace(
                demo=True, address="127.0.0.1:8123", kafka_data="recovery", threads=4,
                web_processes=4, nginx=False,
            ), self.run)
        supervisor = service.Supervisor(SimpleNamespace(
            demo=True, address="127.0.0.1:8123", kafka_data="recovery", threads=4,
            web_processes=4, nginx=True,
        ), self.run)
        self.assertEqual(supervisor.web_ports, [8124, 8125, 8126, 8127])
        self.assertEqual(supervisor.web_names(), ["web-1", "web-2", "web-3", "web-4"])
        self.assertEqual(self.supervisor.web_ports, [8123])
        self.assertEqual(self.supervisor.web_names(), ["web"])

    def proxy_supervisor(self, address="192.168.10.2:8123"):
        return service.Supervisor(SimpleNamespace(
            demo=True, address=address, kafka_data="recovery", threads=4,
            web_processes=2, nginx=True,
        ), self.run)

    def test_proxy_port_range_conflicts(self):
        for address in ("127.0.0.1:65534", "127.0.0.1:9091", "127.0.0.1:13325"):
            with self.assertRaisesRegex(RuntimeError, "port range"):
                self.proxy_supervisor(address)

    def test_proxy_backend_public_host_and_loopback_bind(self):
        s = self.proxy_supervisor()
        s.env = {}
        with patch.object(s, "start_child") as start, patch.object(
            s, "wait_ready", side_effect=lambda name, probe: probe()
        ), patch.object(service, "http_ready", return_value=True) as ready, patch.object(s, "start_nginx"):
            s.start_apps()
        self.assertEqual(s.web_host, "127.0.0.1")
        for call, port in zip(start.call_args_list[1:], [8124, 8125]):
            self.assertEqual(call.kwargs["env"]["ACCOUNTING_CAMPUS_ADDRESS"], "192.168.10.2:8123")
            self.assertEqual(call.args[1][-2:], ["--bind-address", f"127.0.0.1:{port}"])
        self.assertEqual([c.args for c in ready.call_args_list], [("127.0.0.1", 8124), ("127.0.0.1", 8125)])
        self.assertTrue(all(c.kwargs["host_header"] == "192.168.10.2:8123" for c in ready.call_args_list))

    def test_proxy_readiness_host_header(self):
        with patch.object(service.urllib.request, "build_opener") as build:
            response = build.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"login"
            self.assertTrue(service.http_ready("127.0.0.1", 8124, host_header="192.168.10.2:8123"))
            request = build.return_value.open.call_args.args[0]
            self.assertEqual(request.get_header("Host"), "192.168.10.2:8123")

    def test_nginx_configuration_and_signal_use_same_prefix(self):
        s = self.proxy_supervisor()
        binary = self.root / "nginx.exe"
        binary.touch()
        s.args.nginx_home = str(self.root)
        with patch.object(service.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, patch.object(
            s, "start_child"
        ) as start, patch.object(s, "wait_ready"):
            s.start_nginx()
        conf = (self.run / "nginx/nginx.conf").read_text()
        self.assertIn("listen 192.168.10.2:8123;", conf)
        self.assertIn("proxy_set_header Host $http_host;", conf)
        self.assertIn("server 127.0.0.1:8124", conf)
        self.assertIn("proxy_next_upstream off;", conf)
        self.assertEqual(run.call_args.args[0], s.nginx_command() + ["-t"])
        self.assertEqual(start.call_args.args[1], s.nginx_command())
        self.assertTrue(s.nginx_command()[2].endswith(os.sep))

    def test_proxy_recovery_uses_nginx_quit_before_stopping_workers(self):
        self.supervisor = self.proxy_supervisor()
        s = self.supervisor
        for name in ("mysql", "kafka", "nginx", "web-1", "web-2", "consumer"):
            self.child(name, 1 if name == "web-1" else None)
        with patch.object(service.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, patch.object(
            service, "port_ready", return_value=False
        ), patch.object(s, "start_apps") as start:
            s.monitor_checkpoint()
        self.assertEqual(run.call_args.args[0], s.nginx_command() + ["-s", "quit"])
        self.assertFalse((self.run / "nginx.stop").exists())
        self.assertEqual(self.events, ["nginx", "nginx", "web-1", "web-2", "web-2", "consumer", "consumer"])
        start.assert_called_once()
        self.assertEqual(s.restart_count, 1)

    def test_dead_nginx_with_listener_blocks_replacement(self):
        self.supervisor = self.proxy_supervisor()
        s = self.supervisor
        for name in ("mysql", "kafka", "nginx", "web-1", "web-2", "consumer"):
            self.child(name, 1 if name == "nginx" else None)
        with patch.object(service, "port_ready", return_value=True), patch.object(s, "start_apps") as start:
            with self.assertRaisesRegex(RuntimeError, "nginx did not stop cleanly"):
                s.monitor_checkpoint()
        start.assert_not_called()

    def test_nginx_failed_quit_is_not_clean(self):
        self.supervisor = self.proxy_supervisor()
        child = self.child("nginx")
        with patch.object(service.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            self.assertFalse(self.supervisor.stop_nginx())
        child.process.terminate.assert_called_once()

    def test_offset_validation(self):
        self.assertEqual(service.pending_offsets(0, 20, 17), 3)
        self.assertEqual(service.pending_offsets(10, 20, -1001), 10)
        self.assertEqual(service.pending_offsets(0, 0, -1001), 0)
        self.assertEqual(service.pending_offsets(10, 20, 20), 0)
        for args in ((10, 20, 9), (0, 20, 21), (20, 10, 20), (0, 20, -2)):
            with self.assertRaises(RuntimeError):
                service.pending_offsets(*args)

    def test_existing_kafka_storage_required(self):
        data = self.root / "selected"
        data.mkdir()
        with self.assertRaises(RuntimeError):
            service.kafka_config(data)
        (data / "meta.properties").touch()
        (data / "__cluster_metadata-0").mkdir()
        config = service.kafka_config(data)
        self.assertIn(f"log.dirs={data.as_posix()}", config)
        self.assertIn("auto.create.topics.enable=false", config)
        self.assertNotIn("format", config)

    def test_stop_order_and_offset_drain(self):
        for name in ("mysql", "kafka", "consumer", "web"):
            self.child(name)
        with patch.object(service, "queue_lag", side_effect=[2, 0, 0, 0]) as lag, patch.object(
            service.time, "sleep"
        ), patch.object(self.supervisor, "mysql_admin", return_value=True) as shutdown:
            self.assertTrue(self.supervisor.shutdown())
        self.assertEqual(lag.call_count, 4)
        self.assertEqual(self.events, ["web", "consumer", "kafka", "mysql"])
        self.assertTrue((self.run / "web.stop").exists())
        self.assertTrue((self.run / "consumer.stop").exists())
        shutdown.assert_called_once_with("shutdown", timeout=60)

    def test_incomplete_offset_response_is_not_zero_lag(self):
        from confluent_kafka import TopicPartition
        namespace = "test_offsets"
        draft = f"accounting.{namespace}.practice.draft.v1"
        task = f"accounting.{namespace}.teaching.task.v1"
        topic = SimpleNamespace(error=None, partitions={0: SimpleNamespace(error=None, leader=1)})
        with patch("confluent_kafka.admin.AdminClient") as admin, patch("confluent_kafka.Consumer") as client:
            admin.return_value.list_topics.return_value.topics = {draft: topic, task: topic}
            for response in ([], [TopicPartition(draft, 0, 5)],
                             [TopicPartition(draft, 0, 5), TopicPartition(draft, 0, 5)]):
                client.return_value.committed.return_value = response
                with self.assertRaisesRegex(RuntimeError, "incomplete"):
                    service.queue_lag(namespace)
            client.return_value.get_watermark_offsets.assert_not_called()
            client.return_value.committed.return_value = [TopicPartition(draft, 0, 5), TopicPartition(task, 0, 0)]
            client.return_value.get_watermark_offsets.side_effect = [(0, 5), (0, 2)]
            self.assertEqual(service.queue_lag(namespace), 2)

    def test_clean_exit_before_drain_does_not_prove_clean_shutdown(self):
        for name in ("mysql", "kafka", "web"):
            self.child(name)
        self.child("consumer", 0)
        self.supervisor.lag = 0
        with patch.object(service, "queue_lag") as lag, patch.object(
            self.supervisor, "mysql_admin", return_value=True
        ), patch.object(service, "port_ready", return_value=False):
            self.assertFalse(self.supervisor.shutdown())
        lag.assert_not_called()
        self.assertIsNone(self.supervisor.lag)

    def test_final_offset_sample_after_consumer_exit_must_be_zero(self):
        for name in ("mysql", "kafka", "web", "consumer"):
            self.child(name)
        with patch.object(service, "queue_lag", side_effect=[0, 0, 1]), patch.object(
            self.supervisor, "mysql_admin", return_value=True
        ), patch.object(service, "port_ready", return_value=False), patch.object(service.time, "sleep"):
            self.assertFalse(self.supervisor.shutdown())
        self.assertEqual(self.supervisor.lag, 1)

    def test_live_consumer_preserves_data_dependencies(self):
        for name in ("mysql", "kafka", "web", "consumer"):
            self.child(name)
        consumer = self.supervisor.children["consumer"]
        original = self.supervisor.stop_app
        with patch.object(self.supervisor, "stop_app", side_effect=lambda name: (
            False if name == "consumer" else original(name)
        )), patch.object(service, "queue_lag", return_value=0), patch.object(
            service, "port_ready", return_value=False
        ), patch.object(service.time, "sleep"), patch.object(self.supervisor, "mysql_admin") as admin:
            self.assertFalse(self.supervisor.shutdown())
        self.assertIsNone(consumer.poll())
        admin.assert_not_called()
        self.assertNotIn("kafka", self.events)

    def test_live_http_listener_preserves_writer_and_dependencies(self):
        for name in ("mysql", "kafka", "web", "consumer"):
            self.child(name)
        with patch.object(service, "port_ready", return_value=True), patch.object(
            service, "queue_lag"
        ) as lag, patch.object(self.supervisor, "mysql_admin") as admin:
            self.assertFalse(self.supervisor.shutdown())
        lag.assert_not_called()
        admin.assert_not_called()
        self.assertEqual(self.events, ["web"])

    def test_stop_exception_after_web_exit_still_stops_other_services(self):
        for name in ("mysql", "kafka", "web", "consumer"):
            self.child(name)
        original = self.supervisor.stop_app

        def stop(name):
            result = original(name)
            if name == "web":
                raise OSError("stop reporting failed")
            return result

        with patch.object(self.supervisor, "stop_app", side_effect=stop), patch.object(
            service, "queue_lag", return_value=0
        ), patch.object(service, "port_ready", return_value=False), patch.object(
            service.time, "sleep"
        ), patch.object(self.supervisor, "mysql_admin", return_value=True):
            self.assertFalse(self.supervisor.shutdown())
        self.assertEqual(self.events, ["web", "consumer", "kafka", "mysql"])

    def test_offset_failure_is_not_reported_as_clean(self):
        for name in ("mysql", "kafka", "consumer", "web"):
            self.child(name)
        with patch.object(service, "queue_lag", side_effect=RuntimeError("broker unavailable")), patch.object(
            self.supervisor, "mysql_admin", return_value=True
        ):
            self.assertFalse(self.supervisor.shutdown())
        self.assertIsNone(self.supervisor.lag)
        self.assertEqual(self.events, ["web", "consumer", "kafka", "mysql"])

    def test_consumer_failure_closes_web_and_restarts_apps_once(self):
        self.child("mysql")
        self.child("kafka")
        self.child("web")
        self.child("consumer", 1)

        def new_apps():
            self.events.append("start apps")
            self.child("consumer")
            self.child("web")

        with patch.object(self.supervisor, "start_apps", side_effect=new_apps):
            self.supervisor.monitor_checkpoint()
        self.assertEqual(self.events, ["web", "web", "consumer", "start apps"])
        self.assertEqual(self.supervisor.restart_count, 1)
        self.supervisor.children["web"].poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "restart limit"):
            self.supervisor.monitor_checkpoint()

    def test_backend_failure_does_not_restart(self):
        for backend in ("mysql", "kafka"):
            with self.subTest(backend=backend):
                self.supervisor.children.clear()
                for name in ("mysql", "kafka", "consumer", "web"):
                    self.child(name, 1 if name == backend else None)
                with patch.object(self.supervisor, "start_apps") as start:
                    with self.assertRaisesRegex(RuntimeError, f"{backend} exited"):
                        self.supervisor.monitor_checkpoint()
                start.assert_not_called()

    def test_dead_web_with_live_listener_blocks_replacement(self):
        for name in ("mysql", "kafka", "consumer", "web"):
            self.child(name, 1 if name == "web" else None)
        self.supervisor.lag = 0
        with patch.object(service, "port_ready", return_value=True), patch.object(
            self.supervisor, "start_apps"
        ) as start:
            with self.assertRaisesRegex(RuntimeError, "listener still active"):
                self.supervisor.monitor_checkpoint()
        self.assertIsNone(self.supervisor.lag)
        start.assert_not_called()

    def test_duplicate_child_name_cannot_overwrite_owned_process(self):
        old = self.child("web")
        with patch.object(service, "Child") as create:
            with self.assertRaisesRegex(RuntimeError, "has not been retired"):
                self.supervisor.start_child("web", ["unused"])
        create.assert_not_called()
        self.assertIs(self.supervisor.children["web"], old)

    def test_stop_request_targets_current_run(self):
        self.supervisor.status("running")
        lock = service.RuntimeLock(self.root / "lock")
        self.assertTrue(lock.acquire())
        try:
            service.control_action("stop")
            self.assertTrue((self.run / "stop").exists())
        finally:
            lock.release()
        with self.assertRaisesRegex(RuntimeError, "No active"):
            service.control_action("stop")

    def test_child_logs_rotate(self):
        from logging.handlers import RotatingFileHandler

        def compact(path, **kwargs):
            return RotatingFileHandler(path, maxBytes=256, backupCount=3, encoding="utf-8")

        with patch.object(service, "RotatingFileHandler", side_effect=compact):
            child = service.Child("test-log", [
                sys.executable, "-c", "for i in range(50): print('sample log ' + str(i))",
            ], dict(os.environ, PYTHONIOENCODING="utf-8"), self.root)
            try:
                self.assertEqual(child.wait(15), 0)
            finally:
                if child.poll() is None:
                    child.process.terminate()
                    child.wait(10)
        self.assertIn("sample log 49", (self.root / "test-log.log").read_text(encoding="utf-8"))
        backups = list(self.root.glob("test-log.log.*"))
        self.assertGreater(len(backups), 0)
        self.assertLessEqual(len(backups), 3)


@override_settings(DRAFT_KAFKA_ENABLED=True, DRAFT_KAFKA_NAMESPACE="test_supervisor",
                   DRAFT_KAFKA_SERVERS="127.0.0.1:1")
class ConsumerStopTests(SimpleTestCase):
    def test_finishes_batch_then_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            stop = Path(directory) / "stop"
            ready = Path(directory) / "ready"
            consumer = Mock()
            consumer.assignment.return_value = [Mock()]

            def batch(_):
                stop.touch()
                return 1

            command = "teaching.management.commands.kafka_consumer"
            with patch("confluent_kafka.Consumer", return_value=consumer), patch(
                "confluent_kafka.admin.AdminClient"
            ), patch(command + ".ensure_topic"), patch(command + ".signal.signal"), patch(
                command + ".consume_batch", side_effect=batch
            ) as consume:
                call_command("kafka_consumer", stop_file=stop, ready_file=ready, stdout=io.StringIO())
            consume.assert_called_once_with(consumer)
            consumer.close.assert_called_once()
            self.assertTrue(ready.exists())
