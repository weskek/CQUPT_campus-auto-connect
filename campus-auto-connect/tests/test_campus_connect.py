import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

spec = importlib.util.spec_from_file_location('campus', Path(__file__).resolve().parents[1] / 'campus_connect.py')
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

CONFIG = dict(check_interval_seconds=20, failure_threshold=3, retry_seconds=60, max_retry_seconds=900, timeout_seconds=5)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root_patch = patch.object(c, 'ROOT', Path(self.temp.name))
        self.root_patch.start()
        self.check = Mock(return_value=False)
        self.auth = Mock(return_value='accepted')
        self.now = 100
        self.monitor = c.Monitor(None, {}, CONFIG, clock=lambda: self.now, check=self.check, authenticate=self.auth)

    def tearDown(self):
        self.root_patch.stop()
        self.temp.cleanup()

    def test_online_never_logs_in(self):
        self.check.return_value = True
        for _ in range(10):
            self.assertTrue(self.monitor.tick())
        self.auth.assert_not_called()

    def test_failure_threshold_and_backoff_and_recovery(self):
        self.monitor.tick(); self.monitor.tick()
        self.auth.assert_not_called()
        self.monitor.tick()
        self.assertEqual(self.auth.call_count, 1)
        self.now = 159
        self.monitor.tick()
        self.assertEqual(self.auth.call_count, 1)
        self.now = 160
        self.monitor.tick()
        self.assertEqual(self.auth.call_count, 2)
        self.assertEqual(self.monitor.retry_at, 280)
        self.check.return_value = True
        self.monitor.tick()
        self.assertEqual(self.monitor.delay, 60)
        self.assertEqual(self.monitor.failures, 0)

    def test_login_response_is_not_assumed_online(self):
        self.assertFalse(self.monitor.tick(once=True))
        self.auth.assert_called_once()

    def test_retry_after_login_uses_normal_backoff(self):
        self.monitor.tick(once=True)
        self.assertEqual(self.monitor.retry_at, 160)
        self.assertEqual(self.monitor.delay, 120)

    def test_stop_prevents_authentication(self):
        (c.ROOT / 'stop.flag').touch()
        self.monitor.tick(once=True)
        self.auth.assert_not_called()

    def test_six_hour_outage_keeps_retrying_and_recovers(self):
        settings = dict(CONFIG, max_retry_seconds=60)
        monitor = c.Monitor(None, {}, settings, clock=lambda: self.now, check=self.check, authenticate=self.auth)
        attempt_times = []
        def failed_login(*args):
            attempt_times.append(self.now)
            raise c.SafeError('模拟学校网络维护')
        self.auth.side_effect = failed_login
        with self.assertLogs(level='INFO'):
            for seconds in range(0, 6 * 3600, 20):
                self.now = seconds
                monitor.tick()
        self.assertGreater(len(attempt_times), 300)
        self.assertEqual(attempt_times[-1] - attempt_times[-2], 60)
        self.assertEqual(monitor.delay, 60)
        self.check.return_value = True
        self.assertTrue(monitor.tick())
        self.assertEqual(monitor.attempts, 0)
        self.assertEqual(monitor.failures, 0)
        self.assertEqual(monitor.retry_at, 0)
        # 恢复后再次断网，也会重新进入重连，而不是结束后台任务。
        self.check.return_value = False
        self.auth.side_effect = None
        self.auth.return_value = 'online'
        monitor.tick(); monitor.tick()
        self.assertTrue(monitor.tick())

    def test_unexpected_network_check_error_does_not_end_main_loop(self):
        monitor = Mock()
        monitor.tick.side_effect = [RuntimeError('hidden details'), False, True]
        stopped = [False]
        def wait(seconds):
            stopped[0] = monitor.tick.call_count >= 3
        with self.assertLogs(level='INFO'):
            c.run_forever(monitor, CONFIG, stopped=lambda: stopped[0], wait=wait)
        self.assertEqual(monitor.tick.call_count, 3)


class WatchdogTests(unittest.TestCase):
    def test_frozen_worker_runs_executable_without_python_script(self):
        with patch.object(c.sys, 'frozen', True, create=True), patch.object(c.sys, 'executable', 'C:\\Example\\CampusConnect.exe'):
            self.assertEqual(c.worker_command(), ['C:\\Example\\CampusConnect.exe', '--worker'])

    def test_source_worker_runs_python_script(self):
        with patch.object(c.sys, 'frozen', False, create=True):
            self.assertEqual(c.worker_command(), [c.sys.executable, '-B', str(c.ROOT / 'campus_connect.py'), '--worker'])

    def test_worker_exit_codes_do_not_exhaust_restarts(self):
        workers = [Mock() for _ in range(8)]
        for i, worker in enumerate(workers):
            worker.poll.return_value = i % 2
        spawn = Mock(side_effect=workers)
        stopped = [False]
        waits = []
        def wait(seconds):
            waits.append(seconds)
            stopped[0] = spawn.call_count == len(workers)
        with self.assertLogs(level='WARNING'):
            c.keep_worker_running(spawn, stopped=lambda: stopped[0], wait=wait)
        self.assertEqual(spawn.call_count, 8)
        self.assertEqual(waits, [10] * 8)

    def test_spawn_errors_are_retried(self):
        spawn = Mock(side_effect=OSError('not logged'))
        stopped = [False]
        def wait(seconds):
            stopped[0] = spawn.call_count >= 5
        with self.assertLogs(level='WARNING'):
            c.keep_worker_running(spawn, stopped=lambda: stopped[0], wait=wait)
        self.assertEqual(spawn.call_count, 5)

    def test_manual_stop_does_not_restart_worker(self):
        worker = Mock()
        worker.poll.return_value = None
        spawn = Mock(return_value=worker)
        c.keep_worker_running(spawn, stopped=Mock(side_effect=[False, True]), wait=Mock())
        spawn.assert_called_once()
        worker.wait.assert_called_once_with(timeout=120)


class ProtocolTests(unittest.TestCase):
    def test_captive_html_is_not_internet(self):
        http = Mock()
        http.get.return_value = (200, b'<html>Login</html>')
        self.assertFalse(c.internet_available(http))

    def test_secondary_probe_can_confirm_internet(self):
        http = Mock()
        http.get.side_effect = [TimeoutError(), (204, b'')]
        self.assertTrue(c.internet_available(http))

    @unittest.skipUnless(c.os.name == 'nt', 'Windows DPAPI')
    def test_dpapi_roundtrip(self):
        data = b'{"account":"test","password":"dummy-secret"}'
        protected = c.dpapi(data)
        self.assertNotIn(b'dummy-secret', protected)
        self.assertEqual(c.dpapi(protected, decrypt=True), data)


if __name__ == '__main__':
    unittest.main()
