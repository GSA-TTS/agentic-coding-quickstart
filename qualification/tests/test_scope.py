"""Windows/MSB bounded scope survives the normal recording and PR path."""

import json
from dataclasses import asdict, replace
import sys
import tempfile
from pathlib import Path

import unittest
from unittest import mock

from fixtures import ROOT, document

from qualification import host
from qualification.ledger import (append_entry, binding_problem, entry_from_transcript,
                                  historical_identity, load_ledger, parse_ledger, verify_evidence)
from qualification.model import Environment, canonical_transcript_bytes
from qualification.runner import run_cell, transcript_document

LINE = "QUALIFY-SCOPE skipped=ro_host_config,ro_effect basis=canary"
SCOPE = {"skipped": ["ro_host_config", "ro_effect"], "basis": "canary"}


def environment(os="Windows", backend="msb"):
    return Environment(os, "fixture", "x86_64", "wsl2" if os == "Windows" else "kvm",
                       backend, "0.7.7", "fixture", "a" * 40, "b" * 64, "none")


def execute(stderr, env=None):
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / "oracle.py"
        script.write_text(f"import sys; sys.stderr.write({stderr!r})", encoding="utf-8")
        return transcript_document(run_cell([sys.executable, str(script)], env or environment(), timeout=5))


def standard_run(tmp_path, stderr):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "qualify-backend-cell").write_text(
        f"import sys; sys.stderr.write({stderr!r})\n", encoding="utf-8")
    h = host.Host("Windows", "x86_64", "fixture", "wsl2", "windows-x64")
    out = tmp_path / "out"
    command = host.harness_command(h, "msb", "0.7.7", "a" * 40, "b" * 64, out, 5)
    return h, host.run_backend(command, out, "msb", cwd=tmp_path)


def v1_windows_document():
    doc = document()
    doc["attempts"][0]["environment"].update(os="Windows", hypervisor="wsl2")
    return doc


def historical_windows_entries():
    ledger = load_ledger(ROOT / "docs/qualification-ledger.json")
    return [e for e in ledger.entries if (e.backend, e.platform) == ("msb", "windows-x64")]


def historical_doc(entry):
    return {k: v for k, v in asdict(entry).items() if k not in ("oracle", "oracle_sha256", "scope")}


class ScopeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp_path = Path(directory.name)

    def test_exit_zero_scope_is_retained_not_just_exit_detail(self):
        doc = execute(LINE + "\n")
        self.assertEqual(doc["outcome"], "PASS")
        self.assertEqual(doc["attempts"][0]["scope"], SCOPE)
        self.assertEqual(doc["attempts"][0]["detail"], "exit 0")

    def test_missing_malformed_duplicate_and_hostile_scope_block(self):
        texts = ["", LINE + "\n" + LINE, LINE + " extra=hostile",
                 "QUALIFY-SCOPE skipped=unknown basis=canary",
                 "\x1b" + LINE, LINE + "\x00", LINE + "x" * 100000]
        for index, text in enumerate(texts):
            with self.subTest(case=index):
                doc = execute(text)
                self.assertEqual(doc["outcome"], "BLOCKED")
                attempt = doc["attempts"][0]
                self.assertIsNone(attempt["scope"])
                self.assertIn("scope line", attempt["detail"])
                if text:
                    self.assertNotIn(text, canonical_transcript_bytes(doc).decode())

    def test_unrelated_hostile_output_is_not_persisted(self):
        hostile = "not-evidence" * 10000 + "\x00\x1b"
        doc = execute(hostile + "\n" + LINE + "\r\n")
        self.assertEqual(doc["outcome"], "PASS")
        self.assertEqual(doc["attempts"][0]["scope"], SCOPE)
        self.assertNotIn("not-evidence", canonical_transcript_bytes(doc).decode())

    def test_other_cells_do_not_need_or_keep_scope(self):
        for os, backend in [("Linux", "msb"), ("Darwin", "msb"), ("Windows", "sbx")]:
            with self.subTest(os=os, backend=backend):
                doc = execute("", environment(os, backend))
                self.assertEqual(doc["outcome"], "PASS")
                self.assertEqual(doc["schema_version"], 1)
                self.assertNotIn("scope", doc["attempts"][0])

    def test_standard_recording_pr_and_verify_evidence_round_trip(self):
        h, result = standard_run(self.tmp_path, LINE + "\n")
        self.assertEqual(result.status, "PASS")
        doc = json.loads(result.transcript.read_bytes())
        self.assertEqual(doc["schema_version"], 2)
        self.assertEqual(doc["attempts"][0]["scope"], SCOPE)
        ledger = self.tmp_path / "ledger.json"
        ledger.write_text(json.dumps({"schema_version": 1, "entries": [], "waivers": []}))
        with mock.patch.object(host, "_git_at", return_value={"oracle_digest": lambda rev, path: "d" * 64}):
            host.apply_results(ledger, [result], h, False)
        entry = parse_ledger(json.loads(ledger.read_bytes())).entries[0]
        self.assertEqual(entry.scope, SCOPE)
        _, body = host.pr_text(h, [result], "a" * 40)
        visible = body.split("<details>")[0]
        self.assertIn("**Windows/MSB scope:** skipped `ro_host_config`, `ro_effect`", visible)
        self.assertIn("standalone canary", visible)
        from qualification.gate import main
        body_path = self.tmp_path / "body.md"
        body_path.write_text(body)
        self.assertEqual(main(["--ledger", str(ledger), "verify-evidence", str(body_path)]), 0)

    def test_standard_missing_scope_is_not_recordable(self):
        _, result = standard_run(self.tmp_path, "")
        self.assertEqual(result.status, "BLOCKED")
        self.assertFalse(host._recordable(result, True))

    def test_evidence_rejects_unallowlisted_scope(self):
        scopes = [{"skipped": ["unknown"], "basis": "canary"},
                  {**SCOPE, "extra": "hostile"}, "hostile", {}]
        for scope in scopes:
            with self.subTest(scope=scope):
                doc = execute(LINE + "\n")
                doc["attempts"][0]["commands"] = ["scripts/qualify-backend-cell", "--backend", "msb"]
                doc["attempts"][0]["scope"] = scope
                with self.assertRaisesRegex(ValueError, "scope"):
                    entry_from_transcript(doc, canonical_transcript_bytes(doc), oracle_digest=lambda r, p: "d" * 64)

    def test_new_v1_windows_pass_is_not_recordable(self):
        doc = execute("", environment("Linux"))
        doc["attempts"][0]["commands"] = ["scripts/qualify-backend-cell", "--backend", "msb"]
        doc["attempts"][0]["environment"].update(os="Windows", hypervisor="wsl2")
        raw = canonical_transcript_bytes(doc)
        with self.assertRaisesRegex(ValueError, "Windows/MSB PASS requires schema v2 and scope"):
            entry_from_transcript(doc, raw, oracle_digest=lambda r, p: "d" * 64)

    def test_manual_v1_windows_pass_cannot_enter_ledger(self):
        from qualification.gate import main
        for route in ["host", "gate"]:
            with self.subTest(route=route):
                doc = v1_windows_document()
                transcript = self.tmp_path / "transcript.json"
                transcript.write_bytes(canonical_transcript_bytes(doc))
                ledger = self.tmp_path / "ledger.json"
                ledger.write_text(json.dumps({"schema_version": 1, "entries": []}))
                before = ledger.read_bytes()
                with (mock.patch.object(host, "_git_at", return_value={"oracle_digest": lambda rev, path: "d" * 64}),
                      mock.patch("qualification.gate.git_oracle_digest", return_value="d" * 64)):
                    if route == "host":
                        h = host.Host("Windows", "x86_64", "fixture", "wsl2", "windows-x64")
                        with self.assertRaisesRegex(ValueError, "requires schema v2 and scope"):
                            host.apply_results(ledger, [host.Result("msb", "PASS", transcript=transcript)], h, False)
                    else:
                        self.assertEqual(main(["--ledger", str(ledger), "record", str(transcript)]), 2)
                self.assertEqual(ledger.read_bytes(), before)

    def test_three_committed_historical_windows_entries_still_verify_identity(self):
        from datetime import datetime, timezone
        entries = historical_windows_entries()
        self.assertEqual(len(entries), 3)
        for entry in entries:
            with self.subTest(rev=entry.rev):
                self.assertTrue(historical_identity(entry))
                self.assertEqual(parse_ledger({"schema_version": 1, "entries": [historical_doc(entry)]}).entries, (entry,))
                self.assertIsNone(binding_problem(entry, lambda r, p: None, datetime(2026, 12, 9, tzinfo=timezone.utc)))

    def test_historical_verification_rebuild_is_separate_from_recording(self):
        # Original release bytes are not stored in the repository. Synthetic bytes
        # exercise the exact identity comparison; real digest validation is tested above.
        from qualification import evidence, ledger
        from qualification.ledger_schema import Ledger
        for entry in historical_windows_entries():
            with self.subTest(rev=entry.rev):
                doc = v1_windows_document()
                attempt = doc["attempts"][0]
                attempt["recorded_at"] = entry.recorded_at
                attempt["environment"].update({f: getattr(entry, f) for f in
                                               ("backend_version", "os_build", "arch", "hypervisor", "rev", "artifact_sha256")})
                digest = mock.Mock()
                digest.hexdigest.return_value = entry.transcript_sha256
                raw = canonical_transcript_bytes(doc)
                with mock.patch.object(evidence.hashlib, "sha256", return_value=digest):
                    self.assertEqual(verify_evidence(Ledger((entry,), (), {}), [raw]), [(entry.transcript_sha256, None)])
                    with self.assertRaisesRegex(ValueError, "requires schema v2 and scope"):
                        ledger.entry_from_transcript(doc, raw, oracle_digest=lambda r, p: "d" * 64)
                    attempt["recorded_at"] = "2026-12-09T00:00:00+00:00"
                    changed_raw = canonical_transcript_bytes(doc)
                    with self.assertRaisesRegex(ValueError, "requires schema v2 and scope"):
                        ledger.entry_from_transcript(doc, changed_raw, oracle_digest=lambda r, p: "d" * 64,
                                                     _historical_entry=entry)

    def test_historical_windows_identity_cannot_be_reused(self):
        from qualification.ledger import scope_problem
        fields = ["transcript_sha256", "rev", "recorded_at", "backend_version",
                  "oracle", "oracle_sha256", "artifact_sha256"]
        for field in fields:
            with self.subTest(field=field):
                entry = historical_windows_entries()[0]
                value = {"recorded_at": "2026-11-07T18:42:58+00:00", "backend_version": "0.7.12"}.get(
                    field, "f" * len(getattr(entry, field)))
                mutated = replace(entry, **{field: value or "f"})
                self.assertFalse(historical_identity(mutated))
                self.assertIn("requires schema v2 and scope", scope_problem(mutated, historical=True))
                if field not in ("oracle", "oracle_sha256"):
                    with self.assertRaisesRegex(ValueError, "requires schema v2 and scope"):
                        parse_ledger({"schema_version": 1, "entries": [historical_doc(mutated)]})

    def test_direct_append_refuses_even_a_grandfathered_windows_pass(self):
        ledger = self.tmp_path / "ledger.json"
        ledger.write_text(json.dumps({"schema_version": 1, "entries": []}))
        with self.assertRaisesRegex(ValueError, "requires schema v2 and scope"):
            append_entry(ledger, historical_windows_entries()[0])
        self.assertEqual(load_ledger(ledger).entries, ())

    def test_direct_append_refuses_forged_scope(self):
        ledger = self.tmp_path / "ledger.json"
        ledger.write_text(json.dumps({"schema_version": 1, "entries": []}))
        entry = replace(historical_windows_entries()[0], scope={"skipped": [], "basis": "canary"})
        with self.assertRaisesRegex(ValueError, "scope"):
            append_entry(ledger, entry)
        self.assertEqual(load_ledger(ledger).entries, ())

    def test_evaluator_cannot_qualify_a_hand_built_scopeless_entry(self):
        from datetime import datetime, timezone
        from qualification.gate import evaluate
        from qualification.ledger_schema import Ledger
        entry = replace(historical_windows_entries()[0], rev="a" * 40, oracle="scripts/qualify-backend-cell",
                        oracle_sha256="d" * 64)
        statuses = evaluate(Ledger((entry,), (), {"msb": "0.7.11"}), now=datetime(2026, 12, 9, tzinfo=timezone.utc),
                            changed_paths=lambda r: [], oracle_digest=lambda r, p: "d" * 64)
        cell = next(s for s in statuses if (s.backend, s.platform) == ("msb", "windows-x64"))
        self.assertEqual(cell.status, "blocked")
        self.assertIn("requires schema v2 and scope", cell.reason)

    def test_v2_missing_scope_and_wrong_cell_scope_are_rejected(self):
        from qualification.transcript_validation import validated_attempts
        doc = execute(LINE + "\n")
        doc["attempts"][0]["scope"] = None
        with self.assertRaisesRegex(ValueError, "requires scope"):
            validated_attempts(doc)
        doc["attempts"][0]["scope"] = SCOPE
        doc["attempts"][0]["environment"]["os"] = "Linux"
        with self.assertRaisesRegex(ValueError, "scope"):
            validated_attempts(doc)

    def test_scope_entry_field_is_audited_not_only_its_hash(self):
        from qualification.ledger_schema import Ledger
        doc = execute(LINE + "\n")
        doc["attempts"][0]["commands"] = ["scripts/qualify-backend-cell", "--backend", "msb"]
        raw = canonical_transcript_bytes(doc)
        entry = entry_from_transcript(doc, raw, oracle_digest=lambda r, p: "d" * 64)
        result = verify_evidence(Ledger((replace(entry, scope=None),), (), {}), [raw])
        self.assertEqual(result, [(entry.transcript_sha256, "msb/windows-x64: entry differs in scope")])

    def test_scope_line_on_stdout_cannot_satisfy_stderr_contract(self):
        command = [sys.executable, "-c", f"print({LINE!r})"]
        result = run_cell(command, environment(), timeout=5)
        self.assertEqual(result.outcome.value, "BLOCKED")
        self.assertEqual(result.attempts[0].detail, "missing Windows/MSB scope line")

    def test_scope_does_not_turn_failure_into_pass(self):
        from qualification.runner import _completed_run
        for code, text, verdict in [(1, "", "FAIL"), (2, "", "BLOCKED"),
                                    (1, LINE, "FAIL"), (1, LINE + " extra=x", "BLOCKED")]:
            with self.subTest(code=code, text=text):
                attempt = _completed_run(("oracle",), environment(), code, b"", text.encode())
                self.assertEqual(attempt.verdict.value, verdict)


if __name__ == "__main__":
    unittest.main()
