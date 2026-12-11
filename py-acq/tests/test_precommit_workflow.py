"""Offline structure and executed fail-closed contracts for the pre-commit gate."""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / '.github/workflows/pre-commit.yml').read_text()


def job(name):
    return re.search(
        r'^  ' + re.escape(name) + r':\n(.*?)(?=^  [\w-]+:|\Z)', TEXT, re.M | re.S
    ).group(1)


def test_single_required_gate_needs_every_upstream_job():
    gate = job('pre-commit')
    assert 'name: pre-commit\n' in gate
    assert 'needs: [policy, hooks, offline-suite]' in gate
    assert 'if: always()' in gate and 'timeout-minutes: 2' in gate
    assert re.findall(r'^    name: pre-commit$', TEXT, re.M) == ['    name: pre-commit']
    assert re.findall(r'^  ([\w-]+):$', TEXT.split('jobs:\n')[1], re.M) == [
        'policy', 'hooks', 'offline-suite', 'pre-commit'
    ]
    for name, variable in [('policy', 'POLICY_RESULT'), ('hooks', 'HOOKS_RESULT'),
                           ('offline-suite', 'TEST_RESULT')]:
        assert f'{variable}: ${{{{ needs.{name}.result }}}}' in gate
    assert 'continue-on-error' not in gate


def test_matrix_runs_full_suite_and_preserves_pinned_setup():
    hooks, suite = job('hooks'), job('offline-suite')
    assert 'name: pre-commit hooks' in hooks and 'SKIP: test-acq' in hooks
    assert 'pre-commit run --all-files --show-diff-on-failure --color=always --verbose' in hooks
    assert 'timeout-minutes: 25' in hooks
    assert "if: needs.policy.outputs.skip_bats == 'false'" in suite
    assert 'shard: [1, 2, 3]' in suite and 'fail-fast: false' in suite
    assert 'name: acq offline suite (shard ${{ matrix.shard }}/${{ strategy.job-total }})' in suite
    assert 'timeout-minutes: 20' in suite
    assert 'ACQ_BATS_SHARD: ${{ matrix.shard }}/${{ strategy.job-total }}' in suite
    assert 'bash scripts/test-acq-bats 2>&1 | tee' in suite
    assert 'test-acq-bats-changed' not in suite
    assert 'set -euo pipefail' in suite
    assert 'grep -q "^test-acq-bats: shard ${ACQ_BATS_SHARD}:"' in suite
    assert 'BATS_JOB_TIMEOUT_MINUTES: \'20\'' in suite
    assert '--summary-file "$GITHUB_STEP_SUMMARY"' in suite
    for block in (hooks, suite):
        for required in ('submodules: true', "python-version: '3.12'",
                         'Ensure GNU parallel is available', '--require-hashes --requirement',
                         'Check out pinned Patterns validator contract',
                         'rev-parse HEAD)" = "$patterns_ref"', 'chmod -R a-w "$patterns_dir"',
                         'ACQ_TEST_PATTERNS_REPO:', 'ACQ_TEST_PROVIDER_INPUT_PYTHON:',
                         "ACQ_BATS_TIMING: '1'"):
            assert required in block
    assert 'path: ~/.cache/pre-commit' in hooks
    assert 'Check the packaged kit bundle against the pinned Patterns tree' in hooks
    allowed = {
        'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1',
        'actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0',
        'actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9',
    }
    assert set(re.findall(r'uses: (\S+)', TEXT)) == allowed


def test_every_full_suite_environment_provisions_real_hook_dependency():
    bash32 = (ROOT / '.github/workflows/bash32-compat.yml').read_text()
    bash32_suite = bash32.split('  test-acq-bash32:\n', 1)[1].split('  gate:\n', 1)[0]
    for block, invocation in (
        (job('hooks'), 'pre-commit run --all-files'),
        (job('offline-suite'), 'bash scripts/test-acq-bats 2>&1'),
        (bash32_suite, '/opt/bash32/bin/bash scripts/test-acq-bats'),
    ):
        install = 'run: python -m pip install pre-commit==4.7.0'
        assert block.count(install) == 1
        assert block.index(install) < block.index(invocation)
        assert "python-version: '3.12'" in block
        assert 'continue-on-error' not in block.split(install, 1)[0]
    tests = (ROOT / 'test/bats/03-bats-changed.bats').read_text()
    assert 'command -v pre-commit' in tests and 'return 127' in tests
    assert 'skip ' not in tests


@pytest.mark.parametrize(('policy', 'hooks', 'suite', 'skip', 'reason', 'event', 'base', 'ok'), [
    ('success', 'success', 'success', 'false', '', 'push', '', True),
    ('success', 'success', 'success', 'false', '', 'merge_group', '', True),
    ('success', 'success', 'success', 'false', '', 'pull_request', 'main', True),
    ('success', 'success', 'skipped', 'true', 'python-target-pr', 'pull_request',
     'migration/python-cross-platform', True),
    *[(result, 'success', 'success', 'false', '', 'push', '', False)
      for result in ('failure', 'cancelled', 'skipped', '')],
    *[('success', result, 'success', 'false', '', 'push', '', False)
      for result in ('failure', 'cancelled', 'skipped', '')],
    *[('success', 'success', result, 'false', '', 'push', '', False)
      for result in ('failure', 'cancelled', 'skipped', '')],
    *[('success', 'success', result, 'true', 'python-target-pr', 'pull_request',
       'migration/python-cross-platform', False) for result in ('failure', 'cancelled', 'success', '')],
    ('success', 'success', 'skipped', 'true', '', 'pull_request',
     'migration/python-cross-platform', False),
    ('success', 'success', 'skipped', 'true', 'other', 'pull_request',
     'migration/python-cross-platform', False),
    ('success', 'success', 'skipped', 'true', 'python-target-pr', 'push', '', False),
    ('success', 'success', 'skipped', 'true', 'python-target-pr', 'merge_group', '', False),
    ('success', 'success', 'skipped', 'true', 'python-target-pr', 'pull_request', 'main', False),
    ('success', 'success', 'success', '', '', 'push', '', False),
    ('success', 'success', 'success', 'unknown', '', 'push', '', False),
])
def test_gate_executes_fail_closed(policy, hooks, suite, skip, reason, event, base, ok):
    script = job('pre-commit').split('        run: |\n', 1)[1]
    script = '\n'.join(line[10:] for line in script.splitlines())
    result = subprocess.run(['bash', '-c', script], capture_output=True, text=True, env={
        **os.environ, 'POLICY_RESULT': policy, 'HOOKS_RESULT': hooks, 'TEST_RESULT': suite,
        'SKIP_BATS': skip, 'SKIP_REASON': reason, 'EVENT_NAME': event, 'PR_BASE_REF': base,
    })
    assert (result.returncode == 0) == ok, result.stdout + result.stderr
