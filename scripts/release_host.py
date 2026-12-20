"""One-command external VMM acceptance of Stage A packages (ADR-0081)."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import subprocess
import sys
import tempfile
import tarfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from .release_tools import executable
from .release_candidate import MANIFEST, REPOSITORY, WORKFLOW, digest, verify
from .release_msb_cleanup import resource_cleanup
from .release_oracle import load
from .release_progress import run

INFERENCE_MODEL = 'usai/claude-sonnet-5'
INFERENCE_DESTINATION = 'api.gsa.usai.gov'
INFERENCE_BLOCKED = 'BLOCKED: inference JSON event schema was not observed; no inference pass is claimed.'


class InferenceUnavailable(ValueError):
    """Expected advisory refusal, not a failure of required host acceptance."""


def observed_absent(path: Path) -> bool:
    """An unreadable cleanup path is not evidence of removal."""
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def installed_matches(archive: Path, root: Path) -> None:
    """Compare installed regular payload bytes to the frozen archive before running."""
    entries, links = _read_frozen_payload(archive)
    _check_installed_enumeration(root, entries, links)
    _check_installed_boundaries(root)
    _check_installed_links(root, links)
    _check_installed_bytes(root, entries)


def _read_frozen_payload(archive: Path) -> tuple[list, list]:
    links = []
    if archive.suffix == '.zip':
        with zipfile.ZipFile(archive) as packed:
            entries = [(item.filename, packed.read(item)) for item in packed.infolist()
                       if not item.is_dir()]
    else:
        with tarfile.open(archive) as packed:
            entries = []
            for item in packed.getmembers():
                if item.issym():
                    links.append((item.name, item.linkname))
                if item.isfile():
                    stream = packed.extractfile(item)
                    if stream is None:
                        raise ValueError('unreadable candidate archive member')
                    entries.append((item.name, stream.read()))
    return entries, links


def _check_installed_enumeration(root: Path, entries: list, links: list) -> None:
    allowed = {name for name, _ in entries + links}
    for path in root.rglob('*'):
        relative = path.relative_to(root).as_posix()
        if relative.startswith(('py-acq/src/', 'py-acq/runtime/')) and (
            path.is_symlink() or not path.is_dir()
        ) and relative not in allowed:
            raise ValueError('unexpected installed runtime/source entry')


def _check_installed_boundaries(root: Path) -> None:
    for directory in ('py-acq', 'py-acq/src', 'py-acq/runtime'):
        if (root / directory).is_symlink():
            raise ValueError('installed source/runtime boundary is a symlink')


def _check_installed_links(root: Path, links: list) -> None:
    for name, target in links:
        path = root / name
        if not path.is_symlink() or path.readlink().as_posix() != target or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('installed runtime/source symlink differs from frozen archive')


def _check_installed_bytes(root: Path, entries: list) -> None:
    for name, data in entries:
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or not path.is_file() or path.read_bytes() != data:
            raise ValueError('installed payload differs from the frozen candidate')



def native_platform() -> str:
    found = {('Linux', 'x86_64'): 'linux-x86_64', ('Linux', 'aarch64'): 'linux-aarch64',
             ('Darwin', 'arm64'): 'macos-arm64', ('Windows', 'AMD64'): 'windows-x86_64'}
    key = (platform.system(), platform.machine())
    if key not in found:
        raise ValueError('unsupported native host; no Rosetta, musl or Windows ARM64 support')
    if key[0] == 'Linux' and platform.libc_ver()[0] != 'glibc':
        raise ValueError('Linux release requires glibc')
    return found[key]


def retrieve(run_id: str, dist: Path) -> dict:
    if not re.fullmatch(r'[1-9][0-9]*', run_id):
        raise ValueError('numeric Actions run ID required')
    metadata = subprocess.check_output([executable('gh'), 'api',
        f'repos/{REPOSITORY}/actions/runs/{run_id}'], text=True, timeout=60)
    data = json.loads(metadata)
    if (str(data['id']), data['repository']['full_name'], data['path'],
        data['event']) != (
        run_id, REPOSITORY, WORKFLOW, 'workflow_dispatch',
    ):
        raise ValueError('not an official repository workflow run')
    if data['head_branch'] != 'main':
        print('NONPUBLISHING branch candidate: host observations are test results, not release acceptance.', flush=True)
    result = run([executable('gh'), 'run', 'download', run_id, '--repo', REPOSITORY,
                  '--name', 'python-release-candidate', '--dir', str(dist)],
                 label=f'Download candidate from run {run_id}', timeout=300)
    if result.returncode:
        raise ValueError('candidate download failed; check run artifacts, retention, GitHub access and network before retrying')
    candidate = verify(dist)
    if (candidate['run_id'], candidate['run_attempt']) != (run_id, str(data['run_attempt'])):
        raise ValueError('candidate belongs to another run or attempt')
    return candidate


def install(dist: Path, root: Path, candidate: dict) -> list[str]:
    if platform.system() == 'Windows':
        argv = [executable('pwsh'), '-NoProfile', '-File', str(dist / 'install.ps1'),
                '-Channel', 'python', '-Version', candidate['version'], '-Source', str(dist),
                '-InstallDir', str(root), '-Yes', '-NoPrereqCheck']
        runtime = root / 'py-acq/runtime/python.exe'
    else:
        argv = [executable('sh'), str(dist / 'install.sh'), '--channel', 'python',
                '--ref', candidate['version'], '--source', str(dist), '--install-dir', str(root),
                '--bin-dir', str(root.parent / 'bin'), '--yes', '--no-prereq-check']
        runtime = root / 'py-acq/runtime/bin/python3'
    result = run(argv, label='Install exact candidate', timeout=300)
    if result.returncode:
        raise ValueError('candidate installation failed; inspect installer independently')
    name = 'acq-windows-x64.zip' if native_platform() == 'windows-x86_64' else f'acq-{native_platform()}.tar.gz'
    installed_matches(dist / name, root)
    shim = ('import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); '
            'sys.argv[0]="acq_py"; runpy.run_module("acq_py",run_name="__main__")')
    return [str(runtime.resolve()), '-B', '-I', '-c', shim, str(root / 'py-acq/src')]


def oracle_entry(root: Path, command: list[str], backend: str, retain_failed_msb_state: bool = False) -> int:
    """Reuse the live oracle, replacing only its CLI invocation with shipped bytes."""
    module = load()
    # Unit seams may supply a sentinel command; only trace the real packaged
    # runtime shape, never reject an oracle test before it can exercise cleanup.
    if backend == 'msb':
        command = traced_msb_command(root, command)
    original = module._step_runners
    original_names = module.make_names
    original_home = module.private_msb_home
    original_remove_tree = module.remove_tree
    original_teardown = module.Cell.teardown
    private_homes = []
    private_acq_dirs = []
    unclassified_create = False

    def private_home(*args, **kwargs):
        path = original_home(*args, **kwargs)
        if path is not None:
            private_homes.append(path)
        return path

    def remove_tree(path):
        if retain_failed_msb_state and any(Path(path) == home for home in private_homes):
            return
        original_remove_tree(path)

    def cleanup_homes(except_paths: list[Path] = ()) -> bool:
        """Attempt every deferred cleanup; one failure cannot strand later homes."""
        failed = False
        for path in private_homes:
            if path in except_paths or not (path.exists() or path.is_symlink()):
                continue
            try:
                original_remove_tree(path)
            except Exception:
                failed = True
        return not failed

    def teardown(cell):
        handlers = module._ignore_stop_signals()
        try:
            original_teardown(cell)
            if cell.backend == 'msb':
                verdict = resource_cleanup(cell.raw, cell.names.sandbox, cell.names.canary_sandbox)
                print('RELEASE-MSB-RESOURCE-CLEANUP ' + verdict, flush=True)
        finally:
            module._restore_signals(handlers)

    def names(backend, nonce=None):
        value = original_names(backend, nonce)
        # Only generated nonce identifiers enter recovery output. Never print
        # raw oracle output, environment values or credentials.
        print('RELEASE-RECOVERY ' + json.dumps({
            'sandbox': value.sandbox, 'canary_sandbox': value.canary_sandbox,
            'service': value.service, 'provider': value.provider}), flush=True)
        return value

    def runners(env, workspace, names):
        if backend == 'msb' and platform.system() == 'Windows':
            # The oracle isolates ACQ state, including its credential store, on
            # Windows too. Observe those exact directories after oracle cleanup;
            # shared MSB resources are checked separately by resource_cleanup.
            private_acq_dirs.append([Path(env[key]) for key in module.ISOLATED_DIRS])
        _, raw, canary = original(env, workspace, names)

        def acq(args, *, stdin=None, timeout=module.STEP_TIMEOUT):
            nonlocal unclassified_create
            args = structured_exec_args(args)
            result = module.run_process([*command, *args], env=env, stdin=stdin,
                                        timeout=timeout, cwd=str(workspace))
            traces = candidate_msb_trace(args, result)
            if any(trace.startswith('unclassified MSB backend create failure') for trace in traces):
                unclassified_create = True
            for trace in traces:
                print('RELEASE-MSB-CREATE advisory ' + trace, file=sys.stderr, flush=True)
            diagnostic = credential_error(args, result)
            if diagnostic is None:
                diagnostic = create_error(args, result)
            if diagnostic is None:
                diagnostic = exec_error(args, result)
            if diagnostic:
                print('RELEASE-CHECK ' + json.dumps(diagnostic), file=sys.stderr, flush=True)
            return result
        return acq, raw, canary

    module._step_runners = runners
    module.make_names = names
    module.private_msb_home = private_home
    module.remove_tree = remove_tree
    module.Cell.teardown = teardown
    try:
        try:
            status = module.main(['--backend', backend])
        except BaseException:
            cleanup_homes()
            raise
        retained = []
        if retain_failed_msb_state and backend == 'msb' and status != 0 and unclassified_create:
            retained = [path for path in private_homes if path.is_dir() and not path.is_symlink()]
            if len(retained) != 1:
                retained = []
        cleanup_ok = cleanup_homes(retained)
        if not cleanup_ok:
            cleanup_homes()
            retained = []
        if retained:
            print('RELEASE-MSB-RETAINED-STATE ' + str(retained[0]), flush=True)
        # MSB on POSIX keeps its entire catalog/state in a fresh private home.
        # Once that home is absent, its catalog and credential records are gone.
        # This is not proof that hypervisor processes have stopped: keep that
        # separate rather than turning filesystem removal into a cleanup pass.
        state_removed = backend == 'msb' and cleanup_ok and bool(private_homes) and not retained and all(
            not path.exists() and not path.is_symlink() for path in private_homes)
        if backend == 'msb' and platform.system() == 'Windows' and not private_homes:
            state_removed = bool(private_acq_dirs) and all(
                observed_absent(path)
                for directories in private_acq_dirs for path in directories)
        print('RELEASE-STATE-CLEANUP ' + ('PASS' if state_removed else 'BLOCKED'), flush=True)
        return status
    finally:
        module._step_runners = original
        module.make_names = original_names
        module.private_msb_home = original_home
        module.remove_tree = original_remove_tree
        module.Cell.teardown = original_teardown


def recovery_identifiers(output: str) -> dict:
    records = [line.removeprefix('RELEASE-RECOVERY ') for line in output.splitlines()
               if line.startswith('RELEASE-RECOVERY ')]
    if len(records) != 1:
        return {}
    data = json.loads(records[0])
    patterns = {'sandbox': r'acq-qual-(msb|sbx)-[0-9a-f]{8}',
                'canary_sandbox': r'acq-qual-ro-[0-9a-f]{8}',
                'service': r'acqqual[0-9a-f]{8}', 'provider': r'acq-qual-[0-9a-f]{8}'}
    if set(data) != set(patterns) or not all(isinstance(data[k], str) and
        re.fullmatch(pattern, data[k]) for k, pattern in patterns.items()):
        raise ValueError('invalid oracle recovery identifiers')
    return data


def retained_msb_state(output: str) -> str | None:
    lines = [line.removeprefix('RELEASE-MSB-RETAINED-STATE ') for line in output.splitlines()
             if line.startswith('RELEASE-MSB-RETAINED-STATE ')]
    if len(lines) != 1:
        return None
    path = Path(lines[0])
    if not re.fullmatch(r'/(?:private/)?tmp/acq-qual-msb-[0-9A-Za-z_-]+', str(path)):
        return None
    return str(path)


REQUIRED_GATES = ('virtualization', 'private_state_cleanup', 'backend_resource_cleanup')


def outcome(results: dict) -> str:
    # Inference and process-absence cleanup are advisory: MSB offers no supported
    # process-absence API, so 'cleanup' stays reported but cannot gate. A missing
    # required gate is BLOCKED, never an implicit PASS.
    values = [value for checks in results.values() for key, value in checks.items()
              if key not in {'inference', 'cleanup'}]
    missing = not results or any(gate not in checks
                                 for checks in results.values() for gate in REQUIRED_GATES)
    if 'FAIL' in values:
        return 'FAIL'
    return 'BLOCKED' if missing or 'BLOCKED' in values else 'PASS'


_KEY_NAMES = {'type', 'part', 'text', 'id', 'sessionID', 'messageID', 'timestamp', 'time',
              'snapshot', 'reason', 'tokens', 'cost', 'tool', 'callID', 'state', 'error',
              'name', 'data'}
_PART_TYPES = {'step-start', 'step-finish', 'text', 'tool', 'reasoning', 'patch', 'file'}
_EVENT_TYPES = {'text', 'step_start', 'step_finish', 'tool_use', 'error', 'reasoning'}


def _key_summary(mapping: dict) -> str:
    known = sorted(key for key in mapping if key in _KEY_NAMES)
    other = len(mapping) - len(known)
    return ','.join(known + ([f'other{other}'] if other else []))


def safe_inference_shape(output: str) -> str:
    """Diagnostics must never abort the host report, whatever the output holds."""
    try:
        return inference_shape(output)
    except Exception:
        return 'unreadable'


def inference_shape(output: str) -> str:
    """Describe only the event structure of captured output; never any content.

    Reports event types and key names only from fixed vocabularies (anything else
    is counted as "other"), plus whether some text event is exactly the requested
    reply. Values, unknown member names, paths, ids and model text are never included.
    """
    if not isinstance(output, str) or len(output) > 262144:
        return 'unreadable'
    parts = []
    for line in output.splitlines()[:20]:
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            parts.append('non-json')
            continue
        if not isinstance(event, dict):
            parts.append('non-object')
            continue
        kind = event.get('type')
        label = kind if isinstance(kind, str) and kind in _EVENT_TYPES else 'other'
        keys = _key_summary(event)
        body = event.get('part')
        inner = ''
        if isinstance(body, dict):
            inner = '/' + _key_summary(body)
            part_type = body.get('type')
            if isinstance(part_type, str) and part_type in _PART_TYPES:
                label += ':' + part_type
            if label.startswith('text') and body.get('text') == 'READY':
                label += '=READY'
        parts.append(f'{label}[{keys}{inner}]')
    return ' '.join(parts) or 'empty'


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and (not isinstance(value, float) or math.isfinite(value)))


_PART_SCHEMA = {
    'step_start': ('step-start', {'id': str, 'messageID': str, 'sessionID': str, 'type': str}),
    'step_finish': ('step-finish', {'id': str, 'messageID': str, 'sessionID': str, 'type': str,
                                    'reason': str, 'cost': _is_number, 'tokens': dict}),
    'text': ('text', {'id': str, 'messageID': str, 'sessionID': str, 'type': str,
                      'text': str, 'time': dict}),
}
_EVENT_SCHEMA = {'type': str, 'part': dict, 'sessionID': str, 'timestamp': _is_number}


def _fields_match(mapping: dict, schema: dict) -> bool:
    """Require exactly the observed members, each with its observed JSON type."""
    if set(mapping) != set(schema):
        return False
    for key, kind in schema.items():
        value = mapping[key]
        if kind is str or kind is dict:
            if not isinstance(value, kind):
                return False
        elif not kind(value):
            return False
    return True


def inference_event_observed(output: str) -> bool:
    """Accept the observed OpenCode JSONL shape for the requested one-word reply.

    The accepted stream is one to eight events: ``step_start`` and ``step_finish``
    lifecycle events around exactly one ``text`` event whose text is exactly the
    requested reply. Every event and part must have exactly the observed members
    with the observed JSON types and the matching part type; anything else (tool
    use, errors, reasoning, extra or missing members, duplicates, bad JSON) is
    rejected. Captured output is private and must never be reported.
    """
    if not isinstance(output, str) or not output or len(output) > 65536:
        return False
    lines = output.splitlines()
    if not 1 <= len(lines) <= 8:
        return False

    def object_without_duplicates(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError('duplicate JSON object member')
            value[key] = item
        return value

    def reject_constant(name):
        raise ValueError('non-standard JSON constant')

    replies = 0
    for line in lines:
        try:
            event = json.loads(line, object_pairs_hook=object_without_duplicates,
                               parse_constant=reject_constant)
        except (ValueError, RecursionError):
            return False
        if not (isinstance(event, dict) and _fields_match(event, _EVENT_SCHEMA)
                and event['type'] in _PART_SCHEMA):
            return False
        part_type, part_schema = _PART_SCHEMA[event['type']]
        part = event['part']
        if not _fields_match(part, part_schema) or part['type'] != part_type:
            return False
        if event['type'] == 'text':
            if part['text'] != 'READY':
                return False
            replies += 1
    return replies == 1


def inference_consent() -> None:
    """Require an explicit interactive acknowledgement before spending a request."""
    if not sys.stdin.isatty():
        raise InferenceUnavailable('inference requires interactive consent; non-interactive execution is blocked')
    answer = input(f'Spend one real request to {INFERENCE_MODEL} at {INFERENCE_DESTINATION}? [Y/n] ')
    if answer.strip().lower() not in {'', 'y', 'yes'}:
        raise InferenceUnavailable('inference was declined; no request was sent')


INFERENCE_ENV_ALLOWLIST = ('PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE',
                           'TMPDIR', 'TERM', 'XDG_DATA_HOME', 'MSB_HOME', 'SystemRoot', 'USERPROFILE',
                           'LOCALAPPDATA')


def inference_base_environment() -> dict[str, str]:
    """Pass only fixed non-credential variables to the candidate.

    Credentials are never taken from the inherited environment: the candidate
    resolves the user's existing global entry from its own secret store.
    """
    return {key: os.environ[key] for key in INFERENCE_ENV_ALLOWLIST if key in os.environ}


def remove_inference_sandbox(command: list[str], name: str, environment: dict[str, str]) -> bool:
    """Try twice to remove the nonce sandbox, even if an attempt is interrupted.

    An interrupt during removal must not skip the second attempt or the
    unconfirmed-removal notice. The first interrupt seen is re-raised after both
    attempts so the operator's stop request is still honored.
    """
    pending: BaseException | None = None
    for _ in range(2):
        try:
            cleanup = run([*command, '--backend', 'msb', 'rm', name],
                          label='Remove isolated inference sandbox', timeout=120, env=environment)
        except Exception:
            continue
        except BaseException as exc:
            pending = pending or exc
            continue
        if not cleanup.returncode:
            if pending is not None:
                raise pending
            return True
    print(f'msb: inference sandbox removal not confirmed; inspect only {name}', flush=True)
    if pending is not None:
        raise pending
    return False


def inference_check(command: list[str], workspace: Path, private: Path) -> str:
    """Run one isolated MSB inference without exposing output or credentials."""
    inference_consent()
    name = 'acq-release-inference-' + os.urandom(4).hex()
    workspace = workspace / 'inference-workspace'
    workspace.mkdir()
    for child in ('state', 'provenance', 'xdg-state', 'xdg-config'):
        (private / child).mkdir(parents=True, exist_ok=True)
    environment = inference_base_environment()
    environment.update({
        'ACQ_STATE_DIR': str(private / 'state'),
        'ACQ_PROVENANCE_DIR': str(private / 'provenance'),
        'XDG_STATE_HOME': str(private / 'xdg-state'),
        'XDG_CONFIG_HOME': str(private / 'xdg-config'),
    })
    # MSB_HOME is deliberately not redirected: the nonce sandbox is created in the
    # operator's real MSB home so the cached image is reused (a private home costs
    # a ~2 GB pull). Only the generated nonce name is created and removed there.
    # Do not set ACQ_SECRET_STORE_DIR here. This invokes the installed
    # candidate's existing presence-only CLI seam against the user's normal
    # global entry; the host wrapper never receives or emits a secret value.
    secret = run([*command, '--backend', 'msb', 'secret', 'has', '-g', 'usai'],
                 label='Inference credential presence', timeout=30,
                 env=inference_base_environment())
    if secret.returncode:
        return 'BLOCKED'
    attempted_create = False
    status = 'BLOCKED'
    try:
        attempted_create = True
        create = run([*command, '--backend', 'msb', 'create', 'opencode', str(workspace),
                      '--name', name, '--json'], label='Create isolated inference sandbox',
                     timeout=600, env=environment)
        if create.returncode:
            diagnostic = create_error(['--backend', 'msb', 'create'], create)
            print('msb: inference sandbox create failed: '
                  + (diagnostic['category'] if diagnostic else 'unclassified failure'), flush=True)
        else:
            result = run([*command, '--backend', 'msb', 'exec', name, '--', 'opencode', 'run',
                          '--standalone', '--model', INFERENCE_MODEL, '--format', 'json',
                          'Reply only with READY. Do not use tools or inspect files.'],
                         label='Run one inference request', timeout=180, env=environment)
            if result.returncode == 0 and inference_event_observed(result.stdout):
                status = 'PASS'
            else:
                print(f'msb: inference exit {result.returncode}; observed event shape: '
                      f'{safe_inference_shape(result.stdout)}', flush=True)
    finally:
        # Also remove a partially-created nonce sandbox. Output remains captured
        # and unreported regardless of the cleanup result.
        if attempted_create and not remove_inference_sandbox(command, name, environment):
            status = 'BLOCKED'
    return status


def oracle_reason(backend: str, result: subprocess.CompletedProcess) -> str:
    """Publish only fixed diagnostics, never arbitrary credential-bearing output."""
    lines = result.stderr.splitlines()
    if result.returncode == 2 and f'BLOCKED: {backend} CLI is not on PATH' in lines:
        return f'{backend} CLI is not on PATH; install {backend} on this host and retry.'
    if result.returncode == 2 and f'BLOCKED: {backend} CLI did not run' in lines:
        return f'{backend} CLI was found but could not run; check the host installation.'
    if result.returncode == 0:
        return 'Oracle checks passed; inspect separately reported cleanup status.'
    if result.returncode == 1:
        return 'Oracle checks failed; no qualification pass is claimed.'
    return 'Oracle could not complete; check backend installation, login, credentials and virtualization prerequisites.'


def oracle_checks(stderr: str) -> list[dict]:
    """Retain fixed check/category vocabulary; never copy free-form failure detail."""
    allowed = {'provider-credential set', 'provider-credential ls', 'provider-credential rm',
               'secret set usai', 'create', 'ls', 'exec', 'guest credential', 'kit apply',
               'ro-mount canary', 'ro mount record', 'ro mount', 'rm', 'secret set',
               'secret ls', 'secret rm', 'deadline', 'usai key'}
    records = []
    for line in stderr.splitlines():
        if line.startswith('RELEASE-CHECK '):
            if len(line) > 2048:
                continue
            try:
                record = json.loads(line.removeprefix('RELEASE-CHECK '))
            except (ValueError, RecursionError):
                continue
            if (isinstance(record, dict) and set(record) == {'check', 'status', 'category'}
                and isinstance(record['check'], str)
                and record['check'] in {'provider-credential set', 'secret set', 'create', 'exec'}
                and record['status'] == 'FAIL' and isinstance(record['category'], str)
                and record['category'] in {*CREDENTIAL_ERRORS.values(), *CREATE_ERRORS.values(),
                                          *EXEC_ERRORS.values()}):
                if record not in records:
                    records.append(record)
            continue
        if line.startswith('RELEASE-MSB-CREATE advisory '):
            category = line.removeprefix('RELEASE-MSB-CREATE advisory ')
            if category in MSB_CREATE_CATEGORIES:
                status = 'TRACE' if category in {
                    'instrumentation active', 'dispatch entered', 'dispatch returned',
                    'create entered', 'create returned', 'lifecycle entered', 'lifecycle returned'} else 'FAIL'
                record = {'check': 'create', 'status': status, 'category': category}
                if record not in records:
                    records.append(record)
            continue
        match = re.fullmatch(r'(FAIL|BLOCKED): ([^:]+): (.*)', line)
        if not match or match[2] not in allowed:
            continue
        detail = match[3]
        category = 'control assertion failed' if match[1] == 'FAIL' else 'prerequisite or observation unavailable'
        if re.fullmatch(r'exit -?[0-9]{1,3}', detail):
            category = 'command returned nonzero'
        elif detail == 'timed out or could not start':
            category = 'command timed out or could not start'
        elif detail == 'the secret value appeared in captured output':
            category = 'credential non-exposure check failed'
        record = {'check': match[2], 'status': match[1], 'category': category}
        if record not in records:
            records.append(record)
    return records


def candidate_msb_trace(args: list[str], result) -> list[str]:
    """Relay only fixed candidate trace markers from captured stderr."""
    if (args[:3] != ['--backend', 'msb', 'create'] or result is None
        or not isinstance(result.stderr, str) or len(result.stderr) > 65536):
        return []
    return [line.removeprefix('RELEASE-MSB-CREATE ') for line in result.stderr.splitlines()
            if line.startswith('RELEASE-MSB-CREATE ')
            and line.removeprefix('RELEASE-MSB-CREATE ') in MSB_CREATE_CATEGORIES]


CREDENTIAL_ERRORS = {
    'usage': 'credential command rejected its arguments',
    'validation_failed': 'credential input or endpoint validation failed',
    'backend_not_found': 'backend executable unavailable',
    'backend_version_unsupported': 'backend version unsupported',
    'backend_version_unknown': 'backend version could not be determined',
    'secret_unreadable': 'credential store could not be read',
    'provider_auth_failed': 'provider authentication rejected',
    'provider_unreachable': 'provider endpoint unreachable',
    'failure': 'backend or credential operation failed',
}


def credential_error(args: list[str], result) -> dict | None:
    if result is None or result.returncode == 0:
        return None
    operations = {('provider-credential', 'set'): 'provider-credential set',
                  ('secret', 'set'): 'secret set'}
    operation = next((label for tokens, label in operations.items()
                      if any(tuple(args[i:i + 2]) == tokens for i in range(len(args) - 1))), None)
    if not operation:
        return None
    for output in (result.stdout, result.stderr):
        if not isinstance(output, str) or len(output) > 65536:
            continue
        try:
            data = json.loads(output)
        except (ValueError, TypeError, RecursionError):
            continue
        error = data.get('error') if isinstance(data, dict) else None
        if isinstance(error, dict) and isinstance(error.get('code'), str):
            category = CREDENTIAL_ERRORS.get(error['code'])
            if category:
                return {'check': operation, 'status': 'FAIL', 'category': category}
    return None


CREATE_ERRORS = {
    'usage': 'sandbox create arguments rejected',
    'validation_failed': 'sandbox create validation failed',
    'backend_not_found': 'backend executable unavailable',
    'backend_version_unsupported': 'backend version unsupported',
    'backend_version_unknown': 'backend version could not be determined',
    'timeout': 'sandbox creation or readiness timed out',
    'sandbox_exists': 'test sandbox already exists',
    'security_exception': 'sandbox host security verification failed',
    'state_schema_unsupported': 'host state schema unsupported',
    'failure': 'sandbox provisioning operation failed',
}

MSB_CREATE_CATEGORIES = {
    'virtualization or host runtime unavailable',
    'image pull or image availability failed',
    'storage capacity or filesystem operation failed',
    'MSB daemon or socket connection failed',
    'host permission denied',
    'sandbox name collision',
    'MSB create command-line grammar or argument validation failed',
    'MSB workspace, host-config, provider-input, or volume mount setup failed',
    'MSB secret binding or TLS interception setup failed',
    'MSB network, DNS, or TLS setup failed',
    'unclassified MSB backend create failure',
    'unclassified MSB backend create failure with stderr',
    'MSB backend create failure without stderr',
    'create entered',
    'create returned',
    'create exception',
    'lifecycle entered',
    'lifecycle returned',
    'lifecycle exception',
    'instrumentation active',
    'dispatch entered',
    'dispatch returned',
    'dispatch exception',
}

MSB_CREATE_SIGNATURES = (
    (r'\bunknown (?:flag|option)\b', 'MSB create command-line grammar or argument validation failed'),
    (r'\binvalid --volume\b', 'MSB workspace, host-config, provider-input, or volume mount setup failed'),
    (r'\b(?:mount|volume) failed\b', 'MSB workspace, host-config, provider-input, or volume mount setup failed'),
    (r'\binvalid --secret\b', 'MSB secret binding or TLS interception setup failed'),
    (r'\b(?:secret binding|tls intercept(?:ion)?) failed\b', 'MSB secret binding or TLS interception setup failed'),
    (r'\binvalid --net-rule\b', 'MSB network, DNS, or TLS setup failed'),
    (r'\b(?:dns resolution|dns lookup) failed\b', 'MSB network, DNS, or TLS setup failed'),
    (r'\b(?:image pull|pull image) failed\b', 'image pull or image availability failed'),
    (r'\b(?:kvm|hvf|virtualization) unavailable\b', 'virtualization or host runtime unavailable'),
    (r'\b(?:no space left on device|disk full)\b', 'storage capacity or filesystem operation failed'),
    (r'\bdaemon unavailable\b', 'MSB daemon or socket connection failed'),
    (r'\bsocket failed\b', 'MSB daemon or socket connection failed'),
)


def classify_msb_create_stderr(stderr: str) -> str:
    text = stderr.lower()
    for pattern, category in MSB_CREATE_SIGNATURES:
        if re.search(pattern, text):
            return category
    return 'unclassified MSB backend create failure with stderr' if text else 'MSB backend create failure without stderr'

MSB_CREATE_TRACE_SHIM = f'''import re,runpy,sys
sys.path.insert(0,sys.argv.pop(1))
from acq_py import msb
from acq_py.commands import lifecycle
original=msb._run
original_create=msb.create
original_msb_create=lifecycle._msb_create
original_dispatch=lifecycle._create_sandbox
print('RELEASE-MSB-CREATE instrumentation active',file=sys.stderr,flush=True)
def traced_dispatch(*args, **kwargs):
    print('RELEASE-MSB-CREATE dispatch entered',file=sys.stderr,flush=True)
    try:
        result=original_dispatch(*args, **kwargs)
    except Exception:
        print('RELEASE-MSB-CREATE dispatch exception',file=sys.stderr,flush=True)
        raise
    print('RELEASE-MSB-CREATE dispatch returned',file=sys.stderr,flush=True)
    return result
lifecycle._create_sandbox=traced_dispatch
def traced_msb_create(*args, **kwargs):
    print('RELEASE-MSB-CREATE lifecycle entered',file=sys.stderr,flush=True)
    try:
        result=original_msb_create(*args, **kwargs)
    except Exception:
        print('RELEASE-MSB-CREATE lifecycle exception',file=sys.stderr,flush=True)
        raise
    print('RELEASE-MSB-CREATE lifecycle returned',file=sys.stderr,flush=True)
    return result
lifecycle._msb_create=traced_msb_create
def traced_create(*args, **kwargs):
    print('RELEASE-MSB-CREATE create entered',file=sys.stderr,flush=True)
    try:
        result=original_create(*args, **kwargs)
    except Exception:
        print('RELEASE-MSB-CREATE create exception',file=sys.stderr,flush=True)
        raise
    print('RELEASE-MSB-CREATE create returned',file=sys.stderr,flush=True)
    return result
msb.create=traced_create
def traced(argv, **kwargs):
    try:
        result=original(argv, **kwargs)
    except Exception:
        if argv[:1] == ['create']:
            print('RELEASE-MSB-CREATE unclassified MSB backend create failure',file=sys.stderr,flush=True)
        raise
    if argv[:1] == ['create'] and result.returncode:
        text=(result.stderr or '').lower()
        signatures={MSB_CREATE_SIGNATURES!r}
        category='unclassified MSB backend create failure with stderr' if text else 'MSB backend create failure without stderr'
        for pattern,value in signatures:
            if re.search(pattern,text):
                category=value
                break
        print('RELEASE-MSB-CREATE '+category,file=sys.stderr,flush=True)
    return result
msb._run=traced
sys.argv[0]='acq_py'
runpy.run_module('acq_py',run_name='__main__')
'''


def traced_msb_command(root: Path, command: list[str]) -> list[str]:
    expected_source = (root / 'py-acq/src').resolve()
    expected_runtime = root / ('py-acq/runtime/python.exe' if os.name == 'nt' else 'py-acq/runtime/bin/python3')
    if (len(command) != 6 or command[1:4] != ['-B', '-I', '-c']
        or Path(command[0]).resolve() != expected_runtime.resolve()
        or Path(command[5]).resolve() != expected_source):
        return command
    return [*command[:4], MSB_CREATE_TRACE_SHIM, command[5]]


def create_error(args: list[str], result) -> dict | None:
    """Classify create envelopes without copying paths, messages or credentials."""
    if result is None or result.returncode == 0 or args[:3] not in (
        ['--backend', 'msb', 'create'], ['--backend', 'sbx', 'create']
    ):
        return None
    for output in (result.stdout, result.stderr):
        if not isinstance(output, str) or len(output) > 65536:
            continue
        try:
            data = json.loads(output)
        except (ValueError, RecursionError):
            continue
        error = data.get('error') if isinstance(data, dict) else None
        if not isinstance(error, dict) or not isinstance(error.get('code'), str):
            continue
        category = CREATE_ERRORS.get(error['code'])
        if category:
            return {'check': 'create', 'status': 'FAIL', 'category': category}
    return None


EXEC_ERRORS = {
    'unsupported_capability': 'execution transport unsupported',
    'validation_failed': 'execution admission or SDK protocol refused',
    'security_exception': 'execution host trust verification failed',
    'sandbox_not_found': 'execution sandbox absent',
    'timeout': 'execution or cleanup deadline exceeded',
    'failure': 'execution backend operation failed',
    'backend_not_found': 'execution backend unavailable',
    'state_schema_unsupported': 'execution host state schema unsupported',
}


def structured_exec_args(args: list[str]) -> list[str]:
    """Keep oracle execution single-shot; separate host envelopes from guest output."""
    boundary = args.index('--') if '--' in args else len(args)
    if args[:3] == ['--backend', 'msb', 'exec'] and '--json' not in args[:boundary]:
        return ['--json', *args]
    return args


def exec_error(args: list[str], result) -> dict | None:
    """Expose only fixed exec error codes, never requested guest output."""
    tokens = args[1:] if args[:1] == ['--json'] else args
    if (tokens[:3] != ['--backend', 'msb', 'exec'] or result is None
            or result.returncode == 0):
        return None
    output = result.stdout
    boundary = args.index('--') if '--' in args else len(args)
    if '--json' not in args[:boundary]:
        return None
    if not isinstance(output, str) or len(output) > 65536:
        return None
    try:
        data = json.loads(output)
    except (ValueError, RecursionError):
        return None
    error = data.get('error') if isinstance(data, dict) else None
    code = error.get('code') if isinstance(error, dict) else None
    if isinstance(code, str) and code in EXEC_ERRORS:
        return {'check': 'exec', 'status': 'FAIL', 'category': EXEC_ERRORS[code]}
    return None


def host(args) -> int:
    native = native_platform()
    if args.dist and not re.fullmatch(r'[0-9a-f]{64}', args.manifest_sha256):
        raise ValueError('offline execution requires independently trusted --manifest-sha256 from Stage A')
    if args.issue and not re.fullmatch(r'[1-9][0-9]*', args.issue):
        raise ValueError('submission requires an existing numeric issue')
    if args.issue:
        submission_interactive()
    if args.inference and args.backend and args.backend != ['msb']:
        raise ValueError('inference is available only for the required MSB-only host run')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise ValueError('report already exists; choose a new output path')
    with tempfile.TemporaryDirectory(prefix='acq-release-host-') as tmp:
        work = Path(tmp).resolve()
        dist = args.dist.resolve() if args.dist else work / 'dist'
        candidate = verify(dist, args.manifest_sha256) if args.dist else retrieve(args.run, dist)
        expected = digest(dist / MANIFEST)
        print(f"Run https://github.com/{REPOSITORY}/actions/runs/{candidate['run_id']}", flush=True)
        command = install(dist, work / 'installed', candidate)
        results = {}
        diagnostics = {}
        check_diagnostics = {}
        backends = args.backend or ['msb']
        for backend in backends:
            argv = [sys.executable, '-m', 'scripts.release_host', 'oracle', '--backend', backend,
                    '--installed', str(work / 'installed'), '--cli', json.dumps(command)]
            if args.retain_failed_msb_state and backend == 'msb':
                argv.append('--retain-failed-msb-state')
            result = run(argv, label=f'{backend}: VMM/credential/mount acceptance', timeout=2400)
            status = {0: 'PASS', 1: 'FAIL'}.get(result.returncode, 'BLOCKED')
            diagnostics[backend] = oracle_reason(backend, result)
            print(f'{backend}: {diagnostics[backend]}', flush=True)
            check_diagnostics[backend] = oracle_checks(result.stderr)
            for check in check_diagnostics[backend]:
                print(f"{backend}: {check['status']} {check['check']} — {check['category']}", flush=True)
            recovery = recovery_identifiers(result.stdout)
            if recovery:
                print(f'{backend}: cleanup is unconfirmed; inspect only these test resources: '
                      f'{json.dumps(recovery, sort_keys=True)}', flush=True)
            retained = retained_msb_state(result.stdout)
            if retained:
                print(f'{backend}: failed private MSB state retained locally at {retained}; '
                      'inspect logs locally, redact before sharing, then delete it manually.', flush=True)
            # Preserve observed oracle success independently of incomplete
            # cleanup/inference requirements.
            results[backend] = {'virtualization': status}
            lines = [line for line in result.stdout.splitlines()
                     if line.startswith('RELEASE-STATE-CLEANUP ')]
            results[backend]['private_state_cleanup'] = (
                'PASS' if lines == ['RELEASE-STATE-CLEANUP PASS'] else 'BLOCKED')
            results[backend]['cleanup'] = 'BLOCKED'
            resource_lines = [line for line in result.stdout.splitlines()
                              if line.startswith('RELEASE-MSB-RESOURCE-CLEANUP ')]
            resource_status = 'BLOCKED'
            if len(resource_lines) == 1 and resource_lines[0] in {
                'RELEASE-MSB-RESOURCE-CLEANUP PASS', 'RELEASE-MSB-RESOURCE-CLEANUP FAIL'}:
                resource_status = resource_lines[0].rsplit(' ', 1)[1]
            results[backend]['backend_resource_cleanup'] = resource_status
            print(f'{backend}: backend catalog/volume cleanup: {resource_status}; '
                  f'private state cleanup: {results[backend]["private_state_cleanup"]}', flush=True)
            results[backend]['inference'] = 'BLOCKED'
            if args.inference and backend == 'msb':
                try:
                    status = inference_check(command, work, work / 'inference-private-state')
                except (InferenceUnavailable, EOFError, OSError, TimeoutError, subprocess.SubprocessError):
                    # Keep required observations and final byte checks intact.
                    # Never report exception text or swallow operator interrupts.
                    status = 'BLOCKED'
                    print('msb: advisory inference declined or unavailable; no inference pass is claimed.', flush=True)
                results[backend]['inference'] = status
                print('msb: inference ' + (status if status == 'PASS' else INFERENCE_BLOCKED), flush=True)
        verify(dist, expected)
        name = 'acq-windows-x64.zip' if native == 'windows-x86_64' else f'acq-{native}.tar.gz'
        installed_matches(dist / name, work / 'installed')
        verdict = outcome(results)
        report = {'schema': 1, 'kind': 'external-host-observation', 'candidate': candidate,
                  'manifest_sha256': digest(dist / MANIFEST), 'platform': native,
                  'os_build': platform.version(), 'recorded_at': datetime.now(UTC).isoformat(),
                  'results': results, 'diagnostics': diagnostics,
                  'check_diagnostics': check_diagnostics, 'outcome': verdict,
                  'limitations': ['MSB credential substitution is trusted upstream behavior and is not tested here.',
                                  'Oracle teardown is best effort; cleanup must be confirmed independently.',
                                   'Inference is advisory and only runs with explicit interactive consent.',
                                  'OS security prompts and policy acceptance require administrator review.']}
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f"{report['outcome']}: report {args.output}; this is NOT publication approval.")
    if args.issue:
        submit(args.issue, args.output, report)
    return {'PASS': 0, 'FAIL': 1, 'BLOCKED': 2}[verdict]


def submission_interactive() -> None:
    if not sys.stdin.isatty():
        raise ValueError('submission requires interactive consent; non-interactive execution is blocked')


def submission_consent(issue: str, report: dict) -> bool:
    submission_interactive()
    default = report['outcome'] == 'PASS'
    print(f"Repository: {REPOSITORY}; issue: {issue}; outcome: {report['outcome']}; "
          f"platform: {report['platform']}; run id: {report['candidate']['run_id']}; "
          f"default: {'Yes' if default else 'No'}")
    try:
        answer = input(f'Post this report to issue {issue}? [Y/n] ').strip().lower()
    except EOFError:
        return False
    return default if not answer else answer in {'y', 'yes'}


def submit(issue: str, path: Path, report: dict) -> None:
    if not re.fullmatch(r'[1-9][0-9]*', issue):
        raise ValueError('submission requires an existing numeric issue in the official repository')
    if not submission_consent(issue, report):
        print(f'Report kept locally at {path}; submission declined. Post the retained report manually '
              'after fixing the problem; rerunning with --issue alone cannot resubmit it. '
              'Do not rerun host tests just to post the report.')
        return
    body = (f"External host acceptance: **{report['outcome']}**, {report['platform']}\n\n"
            f"Run: https://github.com/{REPOSITORY}/actions/runs/{report['candidate']['run_id']}\n\n"
            '<details><summary>Candidate-bound host report (not publication approval)</summary>\n\n'
            f'```json\n{json.dumps(report, indent=2, sort_keys=True)}\n```\n</details>\n')
    result = subprocess.run([executable('gh'), 'issue', 'comment', issue, '--repo', REPOSITORY,
                             '--body', body], check=False, timeout=60, capture_output=True, text=True)
    if result.returncode:
        raise ValueError('report retained locally; comment submission failed, do not rerun host tests')
    url = result.stdout.strip() if isinstance(result.stdout, str) else ''
    if re.fullmatch(r'https://github\.com/' + re.escape(REPOSITORY)
                    + r'/issues/[1-9][0-9]*#issuecomment-[0-9]+', url):
        print(f'Add this comment link to the approval comment: {url}')
    else:
        print('Link the posted issue comment manually in the approval comment.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', nargs='?', default='host', choices=['host', 'oracle'])
    parser.add_argument('--run', default='')
    parser.add_argument('--dist', type=Path)
    parser.add_argument('--manifest-sha256', default='')
    parser.add_argument('--output', type=Path, default=Path('host-acceptance.json'))
    parser.add_argument('--backend', action='append', choices=['msb', 'sbx'])
    parser.add_argument('--issue', default='')
    parser.add_argument('--installed', type=Path)
    parser.add_argument('--cli', default='')
    parser.add_argument('--retain-failed-msb-state', action='store_true')
    parser.add_argument('--inference', action='store_true',
                        help='with interactive [Y/n] consent, spend one MSB inference request')
    args = parser.parse_args()
    try:
        if args.mode == 'oracle':
            return oracle_entry(args.installed, json.loads(args.cli), args.backend[0], args.retain_failed_msb_state)
        return host(args)
    except (ValueError, OSError, KeyError, TimeoutError, subprocess.SubprocessError) as exc:
        print(f'Host acceptance BLOCKED: {exc}; no publication authorized.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
