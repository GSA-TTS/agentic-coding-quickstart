"""Host reports classify exec refusal without publishing arbitrary output."""

import json
from subprocess import CompletedProcess

import pytest

from scripts.release_host import EXEC_ERRORS, exec_error, oracle_checks, structured_exec_args


@pytest.mark.parametrize('code', list(EXEC_ERRORS))
def test_exec_error_reports_fixed_category_only(code):
    result = CompletedProcess([], 1, json.dumps({'error': {
        'code': code, 'message': 'private arbitrary diagnostic'}}), 'private stderr')
    record = exec_error(['--backend', 'msb', 'exec', 'box', '--json'], result)
    assert record == {'check': 'exec', 'status': 'FAIL', 'category': EXEC_ERRORS[code]}
    assert oracle_checks('RELEASE-CHECK ' + json.dumps(record)) == [record]
    assert 'private' not in json.dumps(record)


@pytest.mark.parametrize('output', ['guest-output', '{}', '{"error":{"code":"unknown"}}'])
def test_exec_diagnostic_never_copies_guest_output(output):
    assert exec_error(['--backend', 'msb', 'exec'], CompletedProcess([], 1, output, '')) is None


@pytest.mark.parametrize('code', list(EXEC_ERRORS))
def test_actual_command_boundary_envelope_is_classified(capsys, code):
    from acq_py.commands import common
    # Exact non-JSON shape used by the live oracle; no second guest invocation.
    args = structured_exec_args(['--backend', 'msb', 'exec', 'box', '--', 'true'])
    assert args[0] == '--json'
    common._operational_failure('exec', code, 'private detail', None, True)
    output = capsys.readouterr()
    record = exec_error(args,
                        CompletedProcess([], 1, output.out, output.err))
    assert record['category'] == EXEC_ERRORS[code]
    assert 'private' not in json.dumps(record)


def test_guest_marker_cannot_spoof_host_failure():
    from acq_py import envelope
    args = structured_exec_args(['--backend', 'msb', 'exec', 'box', '--', 'true'])
    proc = CompletedProcess([], 1, json.dumps(envelope.success('exec', {'exit_code': 1})),
                            'ACQ-EXEC-ERROR security_exception\n')
    assert exec_error(args, proc) is None
    assert exec_error(['--backend', 'msb', 'exec'], proc) is None
