"""Session contract tests include real worker and candidate processes."""

import os
import io
import json
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import msb_live_dev as live
import msb_live_session as session


class SessionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in (*live.ORACLES, live.SOURCE + "/__init__.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# candidate\n")

    def start(self, seconds="1s", scenarios=("qualify-msb",)):
        args = [sys.executable, str(SCRIPTS / "msb_live_dev.py"), "serve",
                "--workspace", str(self.root), "--expires-in", seconds]
        for scenario in scenarios:
            args.extend(["--scenario", scenario])
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        self.assertIn("session ready", process.stdout.readline())
        return process

    def test_duration_is_bounded(self):
        self.assertEqual(session.duration("2h"), 7200)
        for value in ("0s", "9h", "forever", "1.5h", "-1s"):
            with self.assertRaises(ValueError):
                session.duration(value)

    def test_real_session_handles_two_jobs_and_expires(self):
        process = self.start()
        tokens = [live.submit(self.root) for _ in range(2)]
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0, stderr)
        self.assertIn("session expired", stdout)
        for token in tokens:
            status = session.job_status(live, self.root, token)
            self.assertEqual(status["state"], "finished")
            self.assertEqual(status["result"]["outcome"], "BLOCKED")

    def test_stale_requests_and_disallowed_scenarios_are_excluded(self):
        old = live.submit(self.root)
        process = self.start(scenarios=("bash-msb",))
        new = live.submit(self.root)
        process.communicate(timeout=10)
        for token in (old, new):
            self.assertEqual(session.job_status(live, self.root, token)["state"], "excluded")
            self.assertFalse((live.mailbox(self.root) / "results" / f"{token}.json").exists())

    def test_existing_one_job_worker_lock_is_respected(self):
        base = live.mailbox(self.root)
        with (base / "worker.lock").open("a") as stream:
            live.fcntl.flock(stream, live.fcntl.LOCK_EX | live.fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                session.session(live, self.root, 1, {"qualify-msb"})

    def test_cancel_is_idempotent_and_scoped_to_request(self):
        token = live.submit(self.root)
        other = live.submit(self.root)
        for _ in range(2):
            self.assertEqual(session.cancel_job(live, self.root, token)["state"], "cancellation-requested")
        self.assertTrue(session.cancelled(live, live.mailbox(self.root), token))
        self.assertFalse(session.cancelled(live, live.mailbox(self.root), other))
        with self.assertRaises(ValueError):
            session.cancel_job(live, self.root, "../escape")

    def test_cancellation_cannot_supply_a_process_or_command(self):
        token = live.submit(self.root)
        base = live.mailbox(self.root)
        live.write_json(base / "cancellations" / f"{token}.json", {"id": token, "pid": 1})
        with self.assertRaises(ValueError):
            session.cancelled(live, base, token)

    def test_real_candidate_cancellation_preserves_output_and_blocks_pass(self):
        (self.root / live.ORACLES[0]).write_text(
            "import time\nprint('started', flush=True)\ntime.sleep(30)\n")
        calls = 0

        def cancel():
            nonlocal calls
            calls += 1
            return calls >= 2

        result = live.execute(self.root, timeout=10, cancel=cancel)
        self.assertTrue(result["cancelled"])
        self.assertEqual(result["outcome"], "BLOCKED")
        self.assertGreater(result["output"][0]["bytes"], 0)

    def test_expired_job_is_cancelled_and_published(self):
        token = live.submit(self.root)
        base = live.mailbox(self.root)
        path = base / "requests" / f"{token}.json"

        def work(base, path, timeout, cancel):
            self.assertTrue(cancel())
            value = {"id": token, "outcome": "BLOCKED", "cancelled": True}
            live.write_json(base / "results" / path.name, value)
            return value

        with patch.object(live, "work", side_effect=work):
            session.run_job(live, base, path, 0)
        self.assertEqual(session.job_status(live, self.root, token)["state"], "cancelled")

    def test_real_session_sigterm_cleans_active_process(self):
        fake = self.root / "msb"
        fake.write_text("#!/bin/sh\nprintf 'msb 0.7.7\\n'\n")
        fake.chmod(0o755)
        (self.root / live.ORACLES[0]).write_text("import time\ntime.sleep(30)\n")
        with patch.dict(os.environ, {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]}):
            process = self.start(seconds="10s")
        token = live.submit(self.root)
        deadline = time.monotonic() + 5
        while session.job_status(live, self.root, token)["state"] != "running":
            if time.monotonic() >= deadline:
                self.fail("worker never started job")
            time.sleep(0.02)
        process.send_signal(signal.SIGTERM)
        _, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 2, stderr)
        status = session.job_status(live, self.root, token)
        self.assertEqual(status["state"], "cancelled")
        self.assertEqual(status["result"]["outcome"], "BLOCKED")

    def test_existing_one_job_command_is_preserved(self):
        token = live.submit(self.root)
        process = subprocess.run([sys.executable, str(SCRIPTS / "msb_live_dev.py"), "--help"],
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(process.returncode, 0)
        for command in ("worker", "serve", "cancel", "status"):
            self.assertIn(command, process.stdout)
        self.assertEqual(session.job_status(live, self.root, token)["state"], "queued")

    def test_logs_acceptance_heartbeat_and_summary_without_raw_output(self):
        token = live.submit(self.root)
        base = live.mailbox(self.root)
        captured = io.StringIO()

        def work(base, path, timeout, cancel):
            time.sleep(0.3)
            return {"outcome": "PASS", "elapsed_seconds": 0.3,
                    "diagnostics": {"summary": {"passed": 18, "failed": 0}},
                    "output": [{"retained": "RAW_CANDIDATE_MUST_NOT_LOG"}],
                    "cleanup": "attempted; not independently checked"}

        with patch.object(live, "work", side_effect=work), \
                patch.object(session, "HEARTBEAT_SECONDS", 0.01), redirect_stdout(captured):
            session.run_job(live, base, base / "requests" / f"{token}.json", time.monotonic() + 10)
        entries = [json.loads(line) for line in captured.getvalue().splitlines()]
        self.assertEqual(entries[0]["event"], "job accepted")
        self.assertIn("worker monitoring", [entry["event"] for entry in entries])
        self.assertEqual(entries[-1]["event"], "baseline summary")
        self.assertNotIn("RAW_CANDIDATE", captured.getvalue())
        self.assertTrue(all("timestamp" in entry for entry in entries))

    def test_failure_logs_only_sanitized_diagnostics_and_observations(self):
        captured = io.StringIO()
        result = {"outcome": "FAIL", "diagnostics": {"categories": ["provisioning"]},
                  "error_excerpt": {"text": "cannot read <path>"},
                  "source_observations": {"steps": [{"step": "cleanup", "status": "PASS"}]},
                  "output": [{"retained": "RAW_SECRET"}]}
        with redirect_stdout(captured):
            session.log_result(live, "a" * 32, result)
        entries = [json.loads(line) for line in captured.getvalue().splitlines()]
        self.assertEqual(entries[-1]["categories"], ["provisioning"])
        self.assertIn("source observation", [entry["event"] for entry in entries])
        self.assertNotIn("RAW_SECRET", captured.getvalue())

    def test_trusted_copy_contains_all_runtime_modules(self):
        destination = self.root / "trusted"
        destination.mkdir()
        for name in ("msb_live_dev.py", "msb_live_session.py", "msb_live_runtime.py"):
            (destination / name).write_bytes((SCRIPTS / name).read_bytes())
        process = subprocess.run([sys.executable, str(destination / "msb_live_dev.py"), "--help"],
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("serve", process.stdout)


if __name__ == "__main__":
    unittest.main()
