"""Mailbox tests use real files/processes, but do not boot a microVM."""

import importlib.util
import json
import tempfile
import unittest
import sys
from unittest.mock import patch
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/msb_live_dev.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("msb_live_dev", SCRIPT)
assert SPEC and SPEC.loader
live = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(live)


def request(root):
    token = live.submit(root)
    base = live.mailbox(root)
    path = base / "requests" / f"{token}.json"
    return base, path, live.validate(path)


class MailboxTests(unittest.TestCase):
    def setUp(self):
        parent = "/tmp/opencode" if Path("/tmp/opencode").is_dir() else None
        temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in (*live.ORACLES, live.SOURCE + "/__init__.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# candidate\n")

    def test_uncommitted_bytes_are_snapshotted_and_hashed(self):
        base, _, req = request(self.root)
        (self.root / live.SOURCE / "__init__.py").write_text("# later edit\n")
        destination = self.root / "private"
        live.copy_snapshot(base, req, destination)
        self.assertEqual((destination / live.SOURCE / "__init__.py").read_text(), "# candidate\n")
        self.assertEqual(req["source_sha256"], live.identity(live.manifest(live.inventory(destination))))

    def test_invalid_requests_rejected(self):
        cases = [("scenario", "shell"), ("schema", True), ("id", "../escape"),
                 ("files", {"../../escape": "0" * 64}), ("source_sha256", "0" * 64),
                 ("submitted_at", "not-a-date"), ("command", "echo surprise")]
        for field, value in cases:
            with self.subTest(field=field):
                _, path, req = request(self.root)
                req[field] = value
                path.write_text(json.dumps(req))
                with self.assertRaises(ValueError):
                    live.validate(path)

    def test_snapshot_tampering_rejected(self):
        base, _, req = request(self.root)
        (base / "snapshots" / req["id"] / live.ORACLES[0]).write_text("tampered")
        with self.assertRaises(ValueError):
            live.copy_snapshot(base, req, self.root / "private")

    def test_source_symlinks_rejected(self):
        (self.root / live.SOURCE / "link.py").symlink_to(self.root / live.ORACLES[0])
        with self.assertRaises(ValueError):
            live.submit(self.root)

    def test_mailbox_symlinks_rejected(self):
        (self.root / "tmp").symlink_to(self.root)
        with self.assertRaises(ValueError):
            live.mailbox(self.root)

    def test_moving_source_rejected(self):
        original = live.inventory
        count = 0

        def changing(path, scenario="qualify-msb"):
            nonlocal count
            count += 1
            data = original(path, scenario)
            if count == 2:
                data[live.ORACLES[0]] = b"changed"
            return data

        with patch.object(live, "inventory", changing), self.assertRaisesRegex(ValueError, "changed"):
            live.submit(self.root)

    def test_json_publication_does_not_overwrite(self):
        path = self.root / "result.json"
        live.write_json(path, {"first": True})
        with self.assertRaises(FileExistsError):
            live.write_json(path, {"second": True})
        self.assertEqual(json.loads(path.read_text()), {"first": True})

    def test_environment_excludes_credentials_and_stubs(self):
        names = ("GITHUB_TOKEN", "USAI_API_KEY", "SSH_AUTH_SOCK", "PYTHONPATH", "ACQ_MSB_BIN")
        env = dict.fromkeys(names, "must-not-forward")
        env["PATH"] = ".:/usr/bin:relative"
        with patch.dict(live.os.environ, env):
            actual = live.environment()
        self.assertEqual(actual["PATH"], "/usr/bin")
        self.assertNotIn("must-not-forward", actual.values())

    def test_real_process_verdict_and_no_raw_output(self):
        cases = [(0, True, "PASS"), (0, False, "BLOCKED"), (1, False, "FAIL"), (2, False, "BLOCKED")]
        for code, marker, outcome in cases:
            with self.subTest(code=code, marker=marker):
                script = "print('SENSITIVE_TEST_MARKER')\n"
                if marker:
                    script += "print('qualify-backend-cell: PASS backend=msb')\n"
                script += f"raise SystemExit({code})\n"
                (self.root / live.ORACLES[0]).write_text(script)
                result = live.execute(self.root, timeout=10)
                self.assertEqual(result["outcome"], outcome)
                self.assertNotIn("SENSITIVE_TEST_MARKER", json.dumps(result))
                self.assertGreater(result["output"][0]["bytes"], 0)

    def test_timeout_is_blocked(self):
        (self.root / live.ORACLES[0]).write_text("import time\ntime.sleep(10)\n")
        result = live.execute(self.root, timeout=0.05)
        self.assertEqual(result["outcome"], "BLOCKED")
        self.assertTrue(result["timed_out"])

    def test_missing_host_msb_publishes_blocked(self):
        base, path, req = request(self.root)
        with patch.object(live.shutil, "which", return_value=None):
            result = live.work(base, path)
        self.assertEqual(result["outcome"], "BLOCKED")
        self.assertEqual(json.loads((base / "results" / path.name).read_text())["id"], req["id"])

    def test_worker_processes_one_job_and_skips_finished(self):
        base, path, req = request(self.root)
        with patch.object(live.shutil, "which", return_value=None):
            result = live.worker(self.root, wait=0)
        self.assertEqual(result["id"], req["id"])
        self.assertTrue((base / "results" / path.name).exists())
        with self.assertRaisesRegex(ValueError, "no pending"):
            live.worker(self.root, wait=0)

    def test_cooperating_worker_lock(self):
        base = live.mailbox(self.root)
        with (base / "worker.lock").open("a") as stream:
            live.fcntl.flock(stream, live.fcntl.LOCK_EX | live.fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                live.worker(self.root, wait=0)

    def test_manifest_and_snapshot_size_limits(self):
        with patch.object(live, "MAX_BYTES", 1), self.assertRaises(ValueError):
            live.submit(self.root)

    def test_valid_job_returns_versions_and_result(self):
        base, path, req = request(self.root)
        fake = self.root / "msb"
        fake.write_text("#!/bin/sh\nprintf 'msb 0.7.7\\n'\n")
        fake.chmod(0o755)
        with patch.object(live.shutil, "which", return_value=str(fake)), \
                patch.object(live, "execute", return_value={"outcome": "PASS"}):
            result = live.work(base, path)
        self.assertEqual(result["msb_version"], "0.7.7")
        self.assertEqual(result["source_sha256"], req["source_sha256"])

    def test_oversized_output_cannot_pass(self):
        (self.root / live.ORACLES[0]).write_text(
            "print('qualify-backend-cell: PASS backend=msb')\nprint('x' * 1000)\n"
        )
        with patch.object(live, "MAX_OUTPUT", 64):
            self.assertEqual(live.execute(self.root, timeout=10)["outcome"], "BLOCKED")

    def test_bash_snapshot_includes_candidate_adapters(self):
        for name in (*live.BASH_SCRIPTS, "acq.backends/common.sh"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# bash candidate\n")
        token = live.submit(self.root, "bash-msb")
        base = live.mailbox(self.root)
        req = live.validate(base / "requests" / f"{token}.json")
        self.assertIn("acq.backends/common.sh", req["files"])
        destination = self.root / "private"
        live.copy_snapshot(base, req, destination)
        self.assertTrue((destination / "acq").stat().st_mode & 0o111)
        self.assertTrue((destination / "scripts/setup-provider-input-validator").stat().st_mode & 0o111)

    def test_bash_diagnostics_share_only_fixed_labels_and_counts(self):
        observed = live.diagnostics([{"retained": (
            b"secret=DO_NOT_SHARE\nworkspace is inside acq's own directory\n"
            b"command # create-opencode\npassed: 3 failed: 1 skipped: 0 warnings: 2\n"
        )}])
        self.assertIn("workspace_protection", observed["categories"])
        self.assertEqual(observed["step_labels"], ["create-opencode"])
        self.assertEqual(observed["summary"]["failed"], 1)
        self.assertNotIn("DO_NOT_SHARE", json.dumps(observed))

    def test_diagnostics_do_not_misclassify_generic_provider_or_fail_text(self):
        observed = live.diagnostics([{"retained": b"provider-input path\nFAIL provision\n"}])
        self.assertEqual(observed["categories"], [])
        observed = live.diagnostics([{"retained": b"this install lacks its offline bootstrap\n"}])
        self.assertEqual(observed["categories"], ["validator_bootstrap_not_executable"])

    def test_error_excerpt_redacts_credentials_paths_and_controls(self):
        result = live.error_excerpt([{"retained": (
            b"\x1b[31macq: error: cannot read /Users/operator/private/file\x1b[0m\n"
            b"USAI_API_KEY=PRIVATE_VALUE\nAuthorization: Bearer OTHER_VALUE\n"
            b"backend: unavailable\x07\n"
        )}])
        self.assertIn("cannot read <path>", result["text"])
        for value in ("PRIVATE_VALUE", "OTHER_VALUE", "/Users", "\x1b", "\x07"):
            self.assertNotIn(value, result["text"])
        self.assertEqual(result["redacted_lines"], 2)

    def test_error_excerpt_is_bounded_and_reports_truncation(self):
        result = live.error_excerpt([{"retained": b"error: " + b"x" * 1000 + b"\n" * 2
                                     + b"error: more\n" * 100}])
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["text"]), 12000)

    def test_bash_msb_home_is_short_private_and_cleaned(self):
        observed = []

        def probe(snapshot, timeout, scenario, home):
            self.assertEqual(scenario, "bash-msb")
            self.assertTrue(home.is_dir())
            self.assertLessEqual(len(live.os.fsencode(home)), 40)
            self.assertNotIn(str(self.root), str(home))
            observed.append(home)
            return {"outcome": "BLOCKED"}

        with patch.object(live, "execute_process", side_effect=probe):
            live.execute(self.root, scenario="bash-msb")
        self.assertFalse(observed[0].exists())

    def test_environment_does_not_forward_personal_agent(self):
        with patch.dict(live.os.environ, {"SSH_AUTH_SOCK": "/personal/agent"}):
            self.assertNotIn("SSH_AUTH_SOCK", live.environment())

    def test_source_observations_reject_arbitrary_fields_and_incomplete_pass(self):
        value = {"outcome": "PASS", "steps": []}
        def parse():
            return live.source_observations([{"retained": b"SOURCE_RESULT " + json.dumps(value).encode()}])
        self.assertIsNone(parse())
        value["steps"] = [{"step": name, "status": "PASS"} for name in
                          ("discover", "installed-A", "resume-A", "update-B", "cleanup")]
        self.assertEqual(parse(), value)
        value["steps"][0]["secret"] = "must-not-share"
        self.assertIsNone(parse())

    def test_source_fixture_git_is_real_and_revision_moves(self):
        spec = importlib.util.spec_from_file_location("msb_live_source", SCRIPT.with_name("msb_live_source.py"))
        source = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(source)
        repo, env = source.git_fixture(self.root, live.environment())
        first = source.advance(repo, env, "A")
        second = source.advance(repo, env, "B")
        self.assertRegex(first, r"^[0-9a-f]{40}$")
        self.assertNotEqual(first, second)
        self.assertEqual((repo / "tool/revision").read_text(), "B\n")
        clone = self.root / "fetched"
        source.run(["git", "init", "-q", str(clone)], env, self.root)
        source.run(["git", "remote", "add", "origin", "https://github.com/acq-live-fixture/kits.git"], env, clone)
        source.run(["git", "fetch", "-q", "origin", "feature/team"], env, clone)
        actual = source.run([env["LIVE_REAL_GIT"], "rev-parse", "FETCH_HEAD"], env, clone).stdout.strip()
        self.assertEqual(actual, second)

    def test_source_timeout_preserves_partial_diagnostics(self):
        import io
        from contextlib import redirect_stderr

        spec = importlib.util.spec_from_file_location("msb_live_source", SCRIPT.with_name("msb_live_source.py"))
        source = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(source)
        captured = io.StringIO()
        command = [live.sys.executable, "-c", "import time,sys; print('create progress', flush=True); "
                   "print('backend error context', file=sys.stderr, flush=True); time.sleep(10)"]
        with redirect_stderr(captured):
            with self.assertRaises(live.subprocess.TimeoutExpired):
                source.run(command, live.environment(), self.root, timeout=0.1)
        self.assertIn("create progress", captured.getvalue())
        self.assertIn("backend error context", captured.getvalue())
        self.assertIn("interrupted or timed out", captured.getvalue())


if __name__ == "__main__":
    unittest.main()
