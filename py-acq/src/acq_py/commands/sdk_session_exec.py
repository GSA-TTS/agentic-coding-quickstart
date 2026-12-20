"""MSB noninteractive exec admission, independent of interactive foreground."""

from __future__ import annotations

import copy
import json
import sys

from .. import (
    envelope,
    errors,
    fresh_inputs,
    fresh_launch,
    kit_msb,
    kits,
    kitspec,
    lock,
    msb,
    sdk_exec,
    state,
)
from ..runtime_preparation import PreparationError
from . import common, session


def run(name: str, argv: list[str], emit_json: bool) -> int:
    try:
        fresh_launch.require_session_backend()
        with lock.sandbox_lock('msb', name), msb.store_shared():
            result = _locked(name, argv, emit_json)
            if isinstance(result, int):
                return result
    except (msb.MsbError, state.StateSchemaError, lock.SandboxLockTimeout,
            PreparationError, fresh_inputs.FreshInputsError, kits.ProviderSelectionError,
            kitspec.KitSelectionError, AttributeError, OSError, ValueError, KeyError, TypeError) as exc:
        code = errors.STATE_SCHEMA_UNSUPPORTED if isinstance(exc, state.StateSchemaError) else errors.VALIDATION_FAILED
        return common._operational_failure('exec', getattr(exc, 'code', code),
            getattr(exc, 'message', 'bounded SDK exec admission failed; no success reported'),
            getattr(exc, 'remediation', 'verify the sandbox; remove and recreate if quarantined'), emit_json)
    # Emit only after verified terminal, closure, identity and host checks.
    _write(sys.stderr if emit_json else sys.stdout, result.stdout)
    _write(sys.stderr, result.stderr)
    rc = session.hostexec.exit_status(result.exit_code)
    if emit_json:
        print(json.dumps(envelope.success('exec', {'name': name, 'exit_code': rc})))
    return rc


def _write(stream, data: bytes) -> None:
    stream.flush()
    stream.buffer.write(data)
    stream.buffer.flush()


def _locked(name: str, argv: list[str], emit_json: bool) -> sdk_exec.ExecResult | int:
    fresh_launch.session_guard_locked(name)
    record = state.record_read('msb', name)
    if record is None:
        return common._operational_failure('exec', errors.VALIDATION_FAILED,
            'sandbox has no readable host state record', 'create or recreate the sandbox', emit_json)
    gate = common._trusted_gate(record, 'msb', 'exec', name, emit_json)
    if gate is not None:
        return gate
    overlap = common._recorded_workspaces_failure('exec', record, emit_json)
    if overlap is not None:
        return overlap
    before = fresh_launch._inspect(name)
    expected_record, instance = copy.deepcopy(record), fresh_launch._session_instance(name)
    home = str(fresh_launch.resolved_home(name, before))

    def recheck():
        after = fresh_launch._inspect(name)
        if (state.record_read('msb', name) != expected_record
                or fresh_launch._session_instance(name) != instance
                or after['created_at'] != before['created_at']
                or after['active_config'] != before['active_config']
                or str(fresh_launch.resolved_home(name, after)) != home):
            raise fresh_launch._refuse('selected exec record or instance changed')

    # No host credentials, guest git-configuration exec or arbitrary kit setup.
    # The SDK operation is the only user-command dispatch.
    env = dict(entry.split('=', 1) for entry in ['HOME=/home/agent',
        *session.session_env(record, session.ssh_agent.recorded_sock(name)),
        *kit_msb.session_env(name)])
    if set(env) & {key for key, _ in msb.held_read(name).candidates()}:
        raise PreparationError('bound credential environment refused for SDK exec')
    cwd = msb._guest_path(msb.start_directory(name) or record.get('workspace') or common.DEFAULT_GUEST_WORKSPACE)
    sdk_exec.validate(argv, cwd, env, sdk_exec.DEFAULT_TIMEOUT)
    if record.get('agent') == 'opencode':
        fresh_launch.existing_profile(name, record)
        with fresh_launch._prepare_locked(name) as (prepared_check, ca):
            def checked():
                recheck()
                prepared_check()
            env.update(NODE_EXTRA_CA_CERTS=ca, SSL_CERT_FILE=ca, NODE_TLS_REJECT_UNAUTHORIZED='1')
            return sdk_exec.run(name, argv, cwd, env, target_home=home, recheck=checked)
    recheck()
    return sdk_exec.run(name, argv, cwd, env, target_home=home, recheck=recheck)
