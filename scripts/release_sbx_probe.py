"""Focused synthetic SBX credential-write diagnosis; no sandbox or real key."""

from __future__ import annotations

import json
import re
import secrets
import subprocess
import sys
import argparse
import tempfile
from pathlib import Path

from .release_tools import executable


def classify(stderr: str) -> str:
    """Only fixed categories cross the output boundary."""
    text = stderr.lower()
    if 'unknown flag' in text or 'unknown option' in text:
        return 'SBX rejected a command option; check set-custom grammar/version compatibility.'
    if 'login' in text or 'unauthorized' in text or 'not authenticated' in text:
        return 'SBX reported an authentication prerequisite.'
    if 'permission denied' in text or 'access denied' in text:
        return 'SBX reported a host permission failure.'
    if 'connection refused' in text or 'daemon' in text or 'socket' in text:
        return 'SBX reported a daemon/connection problem.'
    if 'invalid' in text or 'required' in text:
        return 'SBX rejected the synthetic request or reported a missing requirement.'
    return 'SBX returned nonzero; no recognized safe diagnostic category.'


def listing(cli: str, env: str, child_env=None) -> list[str]:
    # Use the existing adapter parser rather than assuming a new metadata schema.
    from .release_candidate import ROOT
    sys.path.insert(0, str(ROOT / 'py-acq/src'))
    from acq_py import sbx
    # The parser does not inspect secret values; it normalizes scope/host/env.
    original = sbx._run

    def exact_run(argv, **kwargs):
        return subprocess.run([cli, *argv], env=child_env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=kwargs.get('timeout', 30))

    sbx._run = exact_run
    try:
        entries = sbx._read_listing(timeout=30)
        scopes = sbx._Scopes(timeout=30)
        found = []
        for entry in entries:
            if entry.table != 'custom' or entry.key != env:
                continue
            match = scopes.match(entry.label, sbx._GLOBAL_SCOPE)
            if match is None:
                raise ValueError('Probe entry scope is ambiguous; preserve it for manual inspection.')
            if match:
                found.append(entry.placeholder)
        return found
    except sbx.SbxError:
        raise ValueError('Cannot read SBX secret metadata; cleanup cannot be confirmed.') from None
    finally:
        sbx._run = original


def probe() -> int:
    cli = executable('sbx')
    env = 'QUAL_PROBE_' + secrets.token_hex(8).upper()
    print(f'Synthetic probe environment: {env}; destination: qualify.invalid', flush=True)
    before = listing(cli, env)
    if before:
        raise ValueError('Nonce collision: nothing written; existing entries preserved.')
    status = 2
    try:
        result = subprocess.run([cli, 'secret', 'set-custom', '--host', 'qualify.invalid',
                                 '--env', env, '--value-stdin'],
                                input=secrets.token_hex(24), capture_output=True,
                                text=True, timeout=30)
        if result.returncode:
            print(f'set-custom: FAIL, exit {result.returncode}; {classify(result.stderr)}')
            status = 1
        else:
            print('set-custom: exit 0; checking stored metadata.')
            status = 0 if len(listing(cli, env)) == 1 else 2
            print('Metadata: ' + ('PASS' if status == 0 else 'BLOCKED; expected exactly one entry.'))
    finally:
        cleanup(cli, env)
    return status


def cleanup(cli: str, env: str, child_env=None) -> None:
    for placeholder in (listing(cli, env, child_env) if child_env is not None else listing(cli, env)):
        if not isinstance(placeholder, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,199}', placeholder):
            raise ValueError(f'Unsafe or missing placeholder; inspect only environment {env} manually.')
        result = subprocess.run([cli, 'secret', 'rm', '--placeholder', placeholder, '-f'],
                                env=child_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise ValueError(f'Cleanup failed; inspect only environment {env} manually.')
    if (listing(cli, env, child_env) if child_env is not None else listing(cli, env)):
        raise ValueError(f'Cleanup unconfirmed; inspect only environment {env} manually.')
    print('Cleanup: PASS; no probe entry remains.')


def candidate_probe(run_id: str) -> int:
    from .release_host import credential_error, install, retrieve
    from .release_oracle import load
    cli = executable('sbx')
    oracle = load()
    oracle._install_stop_handlers()
    with tempfile.TemporaryDirectory(prefix='acq-credential-probe-') as tmp:
        work = Path(tmp).resolve()
        candidate = retrieve(run_id, work / 'dist')
        command = install(work / 'dist', work / 'installed', candidate)
        isolated = oracle.isolated_env(work / 'isolated')
        # Match the live oracle's accepted credential/provider naming exactly.
        names = oracle.make_names('sbx')
        print(f'Candidate {candidate["source_sha"]}; probe environment {names.key_env}', flush=True)
        if listing(cli, names.key_env, isolated):
            raise ValueError('Nonce collision: nothing written.')
        try:
            raw = oracle.run_process([cli, 'secret', 'set-custom', '--host', 'qualify.invalid',
                                      '--env', names.key_env, '--value-stdin'],
                                     env=isolated, stdin=names.value, timeout=30, cwd=str(work))
            if raw is None:
                raise ValueError('Isolated raw SBX command timed out or could not start.')
            print(f'Isolated raw SBX: exit {raw.returncode}; ' +
                  ('PASS' if raw.returncode == 0 else classify(raw.stderr)), flush=True)
            if raw.returncode == 0 and len(listing(cli, names.key_env, isolated)) != 1:
                raise ValueError('Raw SBX write metadata missing or ambiguous.')
            cleanup(cli, names.key_env, isolated)
            args = ['--backend', 'sbx', 'provider-credential', 'set', names.provider,
                    names.key_env, '--host', 'qualify.invalid', '--json']
            result = oracle.run_process([*traced_command(command), *args], env=isolated,
                                        stdin=names.value + '\n', timeout=60, cwd=str(work))
            if result is None:
                raise ValueError('Candidate credential command timed out or could not start.')
            diagnostic = credential_error(args, result)
            for trace in trace_records(result.stderr):
                print('Candidate adapter: ' + trace, flush=True)
            print(f'Candidate ACQ credential set: exit {result.returncode}; ' +
                  ('PASS' if result.returncode == 0 else
                   diagnostic['category'] if diagnostic else 'no recognized safe error code'), flush=True)
            # Structured message is inspected only for fixed categories, never printed.
            if result.returncode:
                print('Candidate safe detail: ' + classify(result.stdout + result.stderr), flush=True)
            elif len(listing(cli, names.key_env, isolated)) != 1:
                raise ValueError('Candidate credential write metadata missing or ambiguous.')
            return 0 if raw.returncode == 0 and result.returncode == 0 else 1
        finally:
            previous = oracle._ignore_stop_signals()
            try:
                cleanup(cli, names.key_env, isolated)
            finally:
                oracle._restore_signals(previous)


TRACE_SHIM = '''import runpy,sys
sys.path.insert(0,sys.argv.pop(1))
from acq_py import sbx
from acq_py import provider_creds
from acq_py.commands import creds, common
def boundary(owner, name, label):
    original_call=getattr(owner,name)
    def wrapped(*args, **kwargs):
        print('ACQ-PROBE '+label+' entered',file=sys.stderr,flush=True)
        try:
            result=original_call(*args, **kwargs)
        except Exception:
            print('ACQ-PROBE '+label+' exception',file=sys.stderr,flush=True)
            raise
        print('ACQ-PROBE '+label+' returned',file=sys.stderr,flush=True)
        return result
    setattr(owner,name,wrapped)
for owner,name,label in [(common,'_read_secret_value','credential-input'),(creds,'_set_locked','locked-set'),(provider_creds,'binding_snapshot','binding-snapshot'),(provider_creds,'set_binding','binding-record'),(sbx,'provider_credential_set_locked','adapter-set')]:
    boundary(owner,name,label)
original=sbx._run
def traced(argv, **kwargs):
    operation = 'listing' if argv[:2] == ['secret','ls'] else ('write' if argv[:2] == ['secret','set-custom'] else 'other')
    try:
        result=original(argv, **kwargs)
    except Exception:
        print('ACQ-PROBE '+operation+' exception',file=sys.stderr,flush=True)
        raise
    print('ACQ-PROBE '+operation+(' success' if result.returncode == 0 else ' nonzero'),file=sys.stderr,flush=True)
    if result.returncode:
        text=(result.stderr or '').lower()
        for token, category in [('unknown flag','option-rejected'),('unknown option','option-rejected'),('permission denied','permission-denied'),('unauthorized','authentication'),('login','authentication'),('connection refused','connection'),('invalid','request-rejected')]:
            if token in text:
                print('ACQ-PROBE '+category,file=sys.stderr,flush=True)
                break
    return result
sbx._run=traced
sys.argv[0]='acq_py'
runpy.run_module('acq_py',run_name='__main__')
'''


def traced_command(command: list[str]) -> list[str]:
    if len(command) != 6 or command[1:4] != ['-B', '-I', '-c']:
        raise ValueError('unexpected candidate runtime invocation')
    return [*command[:4], TRACE_SHIM, command[5]]


def trace_records(stderr: str) -> list[str]:
    allowed = {f'{operation} {status}' for operation in ('listing', 'write', 'other')
               for status in ('success', 'nonzero', 'exception')}
    allowed |= {'option-rejected', 'permission-denied', 'authentication', 'connection', 'request-rejected'}
    allowed |= {f'{boundary} {status}' for boundary in
                ('credential-input', 'locked-set', 'binding-snapshot', 'binding-record', 'adapter-set')
                for status in ('entered', 'returned', 'exception')}
    return [line.removeprefix('ACQ-PROBE ') for line in stderr.splitlines()
            if line.startswith('ACQ-PROBE ') and line.removeprefix('ACQ-PROBE ') in allowed]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', default='', help='Compare raw SBX and candidate ACQ in oracle-isolated state')
    args = parser.parse_args()
    try:
        raise SystemExit(candidate_probe(args.run) if args.run else probe())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f'Probe BLOCKED: {exc}', file=sys.stderr)
        raise SystemExit(2)
