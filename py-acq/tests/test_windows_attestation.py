"""Offline PowerShell verifier contract, not native Windows qualification.

Extract real source/generated functions without executing the installer entry
point. On POSIX, pwsh launches an executable fake gh with redirected streams and
paths containing spaces. The fake evaluates the supplied --jq expression using
jq against actual JSON; it does not manufacture a success token for JSON cases.
Windows PowerShell 5.1/native gh argument transport remains a separate gate.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REPO = "GSA-TTS/agentic-coding-quickstart"
URL = f"https://github.com/{REPO}/releases/download/v5.0.0-rc.1"
VALID = [{
    "attestation": {"bundle": {"mediaType": "fixture"}},
    "verificationResult": {
        "signature": {"certificate": {"issuer": "fixture"}},
        "statement": {"subject": [{"name": "acq-windows-x64.zip"}]},
    },
}]
FAILURE = "attestation verification failed for acq-windows-x64.zip"
UPGRADE = "requires gh 2.100.0 or newer with --format json and --jq"


@pytest.fixture(params=["source", "generated"])
def installer(request, tmp_path, monkeypatch):
    if request.param == "source":
        return ROOT / "install.ps1"
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts import release_installers

    dist = tmp_path / "generated release"
    dist.mkdir()
    spec = json.loads((ROOT / "installer/assets.json").read_text())
    for platform in spec["platforms"].values():
        (dist / platform["archive"]).write_bytes(b"offline archive fixture")
    release_installers.generate(dist, "5.0.0-rc.1", "a" * 40)
    return dist / "install.ps1"


def test_windows_attestation_source_uses_machine_result(installer):
    body = installer.read_text().split("function Test-ReleaseAttestation {", 1)[1].split("\n}\n", 1)[0]
    assert not re.search(r"-(?:c|i)?(?:match|eq|like)\s+['\"]Verification succeeded", body, re.I)
    assert "acq-attestation-verified" in body
    assert "--format" in body and "--jq" in body
    assert "2.100.0" in body


# This executable models gh's structured output, including jq evaluation errors.
# Raw stdout overrides are reserved for transport/token corruption and absence.
FAKE_GH = r'''
import json
import os
import subprocess
import sys
from pathlib import Path

case = json.loads(Path(os.environ["ATTEST_CASE"]).read_text())
args = sys.argv[1:]
with Path(os.environ["ATTEST_CALLS"]).open("a") as stream:
    stream.write(json.dumps(args) + "\n")
if args == ["--version"]:
    print(case.get("version", "gh version 2.102.1 (fixture)"))
    sys.exit(case.get("version_rc", 0))
if args == ["attestation", "verify", "--help"]:
    print(case.get("help", "  --format string\n  --jq expression"))
    sys.exit(case.get("help_rc", 0))
if args[:2] != ["attestation", "verify"]:
    sys.exit(90)
if len(args) < 5 or args[2] != os.environ["ATTEST_ARCHIVE"]:
    sys.stderr.write("fixture archive argument mismatch")
    sys.exit(91)
if "--repo" not in args or args[args.index("--repo") + 1] != os.environ["ATTEST_REPO"]:
    sys.stderr.write("fixture repository argument mismatch")
    sys.exit(92)
sys.stderr.write(case.get("stderr", ""))
if "stdout" in case:
    sys.stdout.write(case["stdout"])
    sys.exit(case.get("rc", 0))
if "--format" not in args:
    # Supported gh versions may produce no human-readable text when redirected.
    sys.exit(case.get("rc", 0))
if args[args.index("--format") + 1] != "json" or "--jq" not in args:
    sys.exit(93)
query = args[args.index("--jq") + 1]
result = subprocess.run([os.environ["ATTEST_JQ"], "-r", query],
                        input=case["json"], text=True, capture_output=True, timeout=10)
sys.stdout.write(result.stdout)
sys.stderr.write(result.stderr)
sys.exit(result.returncode or case.get("rc", 0))
'''


def _quote(value):
    return "'" + str(value).replace("'", "''") + "'"


@pytest.fixture
def verify(tmp_path, installer, pwsh_test_settings):
    configured, required = pwsh_test_settings
    pwsh = configured or shutil.which("pwsh")
    if not pwsh:
        if required:
            pytest.fail("PowerShell required but unavailable")
        pytest.skip("pwsh unavailable; behavioral attestation evidence unverified")
    if os.name == "nt":
        pytest.skip("POSIX executable fake; native Windows qualification is separate")
    jq = shutil.which("jq")
    if not jq:
        pytest.fail("jq required to evaluate gh's actual --jq predicate; no constant-token fallback")
    root = tmp_path / "attestation fixture with spaces"
    root.mkdir()
    bindir = root / "fake tools"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
    gh.chmod(0o755)
    archive = root / "acq windows archive.zip"
    archive.write_bytes(b"already checksum-verified fixture")
    calls = root / "calls.jsonl"
    case_path = root / "case.json"
    script = root / "verify.ps1"

    def run(case=None, *, url=URL, is_url=True, disabled=False, env_disabled=False, missing=False):
        case_path.write_text(json.dumps({"json": json.dumps(VALID), **(case or {})}))
        environment = os.environ.copy()
        environment.pop("ACQ_INSTALL_NO_ATTESTATION", None)
        environment.update({
            "PATH": str(bindir) if not missing else str(root / "no tools"),
            "ATTEST_CASE": str(case_path), "ATTEST_CALLS": str(calls),
            "ATTEST_ARCHIVE": str(archive), "ATTEST_REPO": REPO, "ATTEST_JQ": jq,
        })
        if env_disabled:
            environment["ACQ_INSTALL_NO_ATTESTATION"] = "1"
        script.write_text(f"""
$ErrorActionPreference = 'Stop'
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile({_quote(installer)}, [ref]$tokens, [ref]$errors)
if ($errors.Count) {{ throw 'installer parse failed' }}
$loaded = $false
# Load actual preview functions (including any verifier helper), never top-level
# installation or the nested historical stable installer.
foreach ($node in $ast.EndBlock.Statements) {{
    if ($node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ne 'Invoke-StableBashInstall') {{
        . ([scriptblock]::Create($node.Extent.Text))
        if ($node.Name -eq 'Test-ReleaseAttestation') {{ $loaded = $true }}
    }}
}}
if (-not $loaded) {{ throw 'verifier was not extracted' }}
$NoAttestation = ${str(disabled).lower()}
$PackageName = 'acq-windows-x64.zip'
try {{
    Test-ReleaseAttestation -Archive {_quote(archive)} -Resolved @{{IsUrl=${str(is_url).lower()}; Url={_quote(url)}}}
}} catch {{
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}}
""", encoding="utf-8")
        result = subprocess.run([pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
                                env=environment, text=True, capture_output=True, timeout=45)
        trace = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
        return result, trace

    return run


@pytest.mark.parametrize("version", ["2.100.0", "2.102.1", "3.0.0"])
def test_windows_attestation_valid_json_without_human_text(verify, version):
    result, calls = verify({"version": f"gh version {version} (fixture)"}, url=URL.replace("github.com", "GitHub.COM"))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "verified attestation for acq-windows-x64.zip" in result.stdout
    invocation = next(args for args in calls if args[:2] == ["attestation", "verify"] and "--help" not in args)
    assert invocation[invocation.index("--format") + 1] == "json"
    assert "--jq" in invocation
    assert ["--version"] in calls


def _invalid_results():
    cases = [pytest.param(text, id=name) for name, text in [
        ("empty", ""), ("malformed", "{"), ("null", "null"),
        ("object", "{}"), ("empty-array", "[]"), ("empty-entry", "[{}]"),
    ]]
    for name, path, replacement in [
        ("empty-attestation", ["attestation"], {}),
        ("wrong-attestation-type", ["attestation"], []),
        ("missing-verification", ["verificationResult"], None),
        ("empty-certificate", ["verificationResult", "signature", "certificate"], {}),
        ("wrong-certificate-type", ["verificationResult", "signature", "certificate"], "certificate"),
        ("missing-statement", ["verificationResult", "statement"], None),
        ("empty-subject", ["verificationResult", "statement", "subject"], []),
        ("wrong-subject-type", ["verificationResult", "statement", "subject"], {}),
    ]:
        value = copy.deepcopy(VALID)
        target = value[0]
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = replacement
        cases.append(pytest.param(json.dumps(value), id=name))
    cases.append(pytest.param(json.dumps(VALID + [{}]), id="one-valid-one-invalid"))
    return cases


@pytest.mark.parametrize("payload", _invalid_results())
def test_windows_attestation_rejects_incomplete_structured_result(verify, payload):
    result, _ = verify({"json": payload})
    assert result.returncode != 0
    assert FAILURE in result.stderr
    assert "verified attestation" not in result.stdout


@pytest.mark.parametrize("output", [
    "", "Verification succeeded\n", "prefix acq-attestation-verified\n",
    "ACQ-ATTESTATION-VERIFIED\n", "acq-attestation-verified\nextra\n",
    "acq-attestation-verified\nacq-attestation-verified\n",
    " acq-attestation-verified\n",
])
def test_windows_attestation_requires_exact_machine_token(verify, output):
    result, _ = verify({"stdout": output})
    assert result.returncode != 0
    assert FAILURE in result.stderr


@pytest.mark.parametrize("rc", [0, 1])
@pytest.mark.parametrize("diagnostic", [
    "no attestations found\n",
    "Warning: no attestations associated with fixture\n",
    f"Error: HTTP 404: Not Found (https://api.github.com/repos/{REPO}/attestations/sha256:abc123)\n",
])
def test_windows_attestation_genuine_absence_is_informational(verify, rc, diagnostic):
    result, _ = verify({"stdout": "", "stderr": diagnostic, "rc": rc})
    assert result.returncode == 0, result.stderr
    assert "attestation absent" in result.stdout
    assert "verified attestation" not in result.stdout


@pytest.mark.parametrize("case", [
    {"rc": 1},  # Even valid JSON with the right token cannot override failure.
    {"stdout": "", "stderr": "HTTP 401: fixture-auth-denied", "rc": 1},
    {"stdout": "", "stderr": "TLS fixture-transport-failed", "rc": 1},
    {"stdout": "", "stderr": "no attestations found\nfixture-signature-failed", "rc": 1},
    {"stdout": "no attestations found", "rc": 0},
    {"stdout": "unexpected", "stderr": "no attestations found", "rc": 0},
    {"stdout": "", "stderr": "Error: HTTP 404: Not Found (https://api.github.com/repos/other/repo/attestations/sha256:abc123)", "rc": 1},
    {"stdout": "", "stderr": "Error: HTTP 404: Not Found (https://api.github.com/repos/GSA-TTS/agentic-coding-quickstart/releases)", "rc": 1},
    {"stdout": "", "stderr": "prefix no attestations found", "rc": 1},
    {"stdout": "", "stderr": "fixture-remote-detail\x1b[31m https://example.invalid/private", "rc": 1},
])
def test_windows_attestation_failure_is_fixed_and_never_mixed_absence(verify, case):
    result, _ = verify(case)
    assert result.returncode != 0
    assert result.stderr.strip() == (
        FAILURE + "; check gh authentication and network access, then run gh attestation verify on the archive with --repo"
    )
    assert "attestation absent" not in result.stdout
    assert "fixture-remote-detail" not in result.stdout + result.stderr
    assert "\x1b" not in result.stdout + result.stderr


@pytest.mark.parametrize("case", [
    {"version": "gh version 2.99.9 (fixture)"},
    {"version": "gh version 1.100.0 (fixture)"},
    {"version": "gh version 2.100.0-rc.1 (fixture)"},
    {"version": "not a gh version"},
    {"version_rc": 1},
    {"help": "  --jq expression"},
    {"help": "  --format string"},
    {"help": "  --formatting string\n  --jquery expression"},
])
def test_windows_attestation_unsupported_tool_fails_before_verification(verify, case):
    result, calls = verify(case)
    assert result.returncode != 0
    assert UPGRADE in result.stderr
    assert not any(args[:2] == ["attestation", "verify"] and "--help" not in args for args in calls)


@pytest.mark.parametrize("missing", [False, True])
def test_windows_attestation_unavailable_verifier_is_informational(verify, missing):
    result, calls = verify({"help_rc": 1}, missing=missing)
    assert result.returncode == 0, result.stderr
    assert "attestation unavailable" in result.stdout
    assert not any(args[:2] == ["attestation", "verify"] and "--help" not in args for args in calls)


@pytest.mark.parametrize("options", [
    {"disabled": True}, {"env_disabled": True}, {"is_url": False},
    {"url": "https://example.invalid/owner/repo/releases/download/tag"},
    {"url": URL + "?unexpected=1"},
])
def test_windows_attestation_exempt_source_never_invokes_gh(verify, options):
    result, calls = verify(**options)
    assert result.returncode == 0, result.stderr
    assert calls == []
