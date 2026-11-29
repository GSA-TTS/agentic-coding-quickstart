"""Offline contracts for rewrite CI triggers and the independent macOS lane."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / '.github/workflows'
REWRITE = 'migration/python-cross-platform'
NAMES = ('python-quality', 'python-vectors', 'pre-commit', 'windows', 'bash32-compat', 'macos')


def _text(name):
    return (WORKFLOWS / f'{name}.yml').read_text()


def _event(text, name):
    triggers = text.split('\non:\n', 1)[1].split('\nconcurrency:', 1)[0]
    return re.search(r'^  ' + name + r':\n(.*?)(?=^  \w|\Z)', triggers, re.M | re.S).group(1)


@pytest.mark.parametrize('name', NAMES)
def test_exact_branch_triggers_and_pr_isolated_concurrency(name):
    text = _text(name)
    for event in ('pull_request', 'push'):
        block = _event(text, event)
        assert REWRITE in block
        assert '*' not in block
        # Windows and bash32 never ran main pushes: preserve that contract.
        assert ('main' in block) == (event == 'pull_request' or name not in ('windows', 'bash32-compat'))
    assert _event(text, 'merge_group').strip() == 'branches: [main]'
    assert '${{ github.event.pull_request.number || github.ref }}' in text
    assert not re.search(r'^  (pull_request_target|workflow_run):', text, re.M)
    assert 'secrets.' not in text
    assert ': write' not in text
    for line in text.splitlines():
        if 'uses:' in line:
            assert re.search(r'uses: [\w/-]+@[a-f0-9]{40} +# v\d', line), line
    assert text.count('uses: actions/checkout@') == text.count('persist-credentials: false')


@pytest.mark.parametrize('name', ('windows', 'bash32-compat', 'macos'))
def test_relevance_uses_actual_event_base_and_push_runs_everything(name, tmp_path):
    text = _text(name)
    assert 'github.event.merge_group.base_sha || github.event.pull_request.base.sha' in text
    assert 'origin/main' not in text.replace('# Like Windows, diff the actual event base, not origin/main.', '')
    # Execute the real inline script for a push lacking BASE_SHA: no fetch/diff
    # may be attempted, and the expensive work must be selected.
    marker = 'id: filter\n'
    script = text.split(marker, 1)[1].split('        run: |\n', 1)[1].split('\n\n', 1)[0]
    script = '\n'.join(line[10:] for line in script.splitlines())
    output = tmp_path / 'output'
    # On Windows a bare bash can resolve to the WSL launcher. The POSIX sh
    # toolchain used elsewhere in this suite supplies the real Bash alongside it.
    shell = shutil.which('sh')
    assert shell is not None, 'the workflow execution contract needs a POSIX shell'
    bash = shutil.which('bash', path=str(Path(shell).parent))
    assert bash is not None, 'the POSIX shell toolchain must supply Bash'
    result = subprocess.run([bash, '-c', script], env={
        **os.environ, 'EVENT_NAME': 'push', 'BASE_SHA': '',
        'GITHUB_OUTPUT': output.name,
    }, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert output.read_text() == 'relevant=true\n'


def test_precommit_skips_only_bats_for_python_target_prs(tmp_path):
    text = _text("pre-commit")
    policy = text.split("      - name: Select offline-suite policy\n", 1)[1].split("      - name: Install Patterns", 1)[0]
    run = text.split("      - name: Run pre-commit\n", 1)[1]

    assert 'PR_BASE_REF: ${{ github.event.pull_request.base.ref }}' in policy
    assert '[ "$EVENT_NAME" = "pull_request" ] && [ "$PR_BASE_REF" = "migration/python-cross-platform" ]' in policy
    assert 'skip_bats=true' in policy
    assert 'Python-target PR: skipping only pre-commit hook test-acq.' in policy
    assert 'skip_bats=false' in policy
    assert 'SKIP: ${{ steps.policy.outputs.skip_bats == \'true\' && \'test-acq\' || \'\' }}' in run
    assert 'pre-commit run --all-files --show-diff-on-failure --color=always --verbose' in run

    script = policy.split("        run: |\n", 1)[1].split("\n      #", 1)[0]
    script = "\n".join(line[10:] for line in script.splitlines())
    output = tmp_path / "output"
    for event, target, expected in (
        ("pull_request", REWRITE, "skip_bats=true\nskip_reason=python-target-pr\n"),
        ("pull_request", "main", "skip_bats=false\n"),
        ("merge_group", "", "skip_bats=false\n"),
        ("push", "", "skip_bats=false\n"),
    ):
        output.unlink(missing_ok=True)
        result = subprocess.run(["bash", "-c", script], env={
            **os.environ, "EVENT_NAME": event, "PR_BASE_REF": target, "GITHUB_OUTPUT": str(output),
        }, cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert output.read_text() == expected


def test_diff_dry_run_is_relative_to_each_actual_base(tmp_path):
    """Real Git diff: a rewrite-only input is not a change against its own base."""
    def git(*args):
        return subprocess.check_output(['git', '-C', str(tmp_path), *args], text=True).strip()

    git('init', '-q')
    path = tmp_path / 'acq'
    path.write_text('main\n')
    git('add', 'acq')
    main = git('write-tree')
    path.write_text('rewrite\n')
    git('add', 'acq')
    rewrite = git('write-tree')
    (tmp_path / 'prose.txt').write_text('irrelevant\n')
    git('add', 'prose.txt')
    head = git('write-tree')
    assert git('diff', '--name-only', main, head, '--', 'acq') == 'acq'
    assert git('diff', '--name-only', rewrite, head, '--', 'acq') == ''


def test_macos_is_independent_native_offline_and_hash_pinned():
    text = _text('macos')
    assert re.findall(r'^  (\w+):$', text.split('jobs:\n', 1)[1], re.M) == ['macos']
    assert 'runs-on: macos-15' in text and 'timeout-minutes: 30' in text
    assert 'needs:' not in text
    assert 'permissions: {}' in text and '      contents: read' in text
    assert '"$(uname -m)" = arm64' in text
    assert 'runner queue' in text
    assert '-m pytest py-acq/tests -q -rs' in text
    assert '--require-hashes --no-deps --only-binary :all:' in text
    assert "text.split('- platform: macos-arm64\\n', 1)" in text
    assert 'sh scripts/assemble-release macos-arm64' in text
    assert 'sh scripts/gen-provenance' in text
    assert '--source "$AREA/dist"' in text
    assert 'version --json' in text and "d['impl'] == 'python'" in text
    assert "d['acq_version']" in text and "d['source_revision']" in text
    assert '"$AREA/bin/acq-python" --help' in text
    assert '"$AREA/bin/acq-python" backend list --json' in text
    assert 'if: always() && steps.area.outputs.path' in text
    assert '"$RUNNER_TEMP"/acq-macos.*) rm -rf -- "$AREA"' in text


def test_product_test_interpreters_match_the_shipped_runtime_version():
    """Hosted Python supplies test tools; its version must match shipped Python."""
    build = _text('build-assets')
    quality = _text('python-quality')
    shipped = re.search(r'^  ACQ_BUILD_RUNTIME_VERSION: ([0-9.]+)$', build, re.M)
    assert shipped is not None
    pinned_versions = re.findall(r'cpython-([0-9.]+)(?:%2B|\+)', build)
    assert pinned_versions == [shipped.group(1)] * 3
    assert re.search(r'python-' + re.escape(shipped.group(1)) + r'-embed-amd64\.zip', build)
    for name in ('python-quality', 'python-vectors', 'windows', 'macos'):
        text = _text(name)
        configured = re.search(r'^  ACQ_BUILD_RUNTIME_VERSION: ([0-9.]+)$', text, re.M)
        assert configured is not None
        assert configured.group(1) == shipped.group(1)
        assert 'python-version: ${{ env.ACQ_BUILD_RUNTIME_VERSION }}' in text
        if name == 'python-quality':
            assert '--require-shipped-runtime' in text
            guard = f"sys.version_info[:3] != {tuple(map(int, shipped.group(1).split('.')))}"
            assert guard in (ROOT / 'scripts/coverage_shards.py').read_text()
        else:
            assert f"sys.version_info[:3] == {tuple(map(int, shipped.group(1).split('.')))}" in text
    assert "python-version: '3.12'" not in ''.join(_text(name) for name in (
        'python-quality', 'python-vectors', 'windows', 'macos'
    ))
    assert '- name: pytest with sharded coverage (Python 3.14.10)' in quality
    assert 'python -m scripts.coverage_shards worker' in quality
    assert 'python -m scripts.coverage_shards aggregate' in quality


def test_windows_asset_smoke_runs_the_installed_preview_shim():
    build = _text('build-assets')
    assert '& ./dist/install.ps1 -Channel python -Version $fixtureVersion' in build
    assert '& "$env:RUNNER_TEMP/acq-installed/bin/acq-python.cmd" version --json' in build
    assert "if ($data.impl -ne 'python'" in build
