"""Dependency-free decision budget and first-refusal mutation sensitivity."""

import ast
from pathlib import Path

import pytest
from scripts import preview_candidate, preview_provenance, preview_publish_gate

import test_preview_policy_order as policy

ROOT = Path(__file__).resolve().parents[2]


def complexity(function):
    """Count control-flow, Boolean and comprehension decisions conservatively."""
    count = 1
    for node in ast.walk(function):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While,
                             ast.ExceptHandler, ast.IfExp)):
            count += 1
        elif isinstance(node, ast.BoolOp):
            count += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            count += 1 + len(node.ifs)
        elif isinstance(node, ast.Match):
            count += len(node.cases)
    return count


def test_preview_functions_stay_within_decision_budget():
    violations = []
    for path in sorted((ROOT / 'scripts').glob('preview_*.py')):
        for function in ast.walk(ast.parse(path.read_text())):
            if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decisions = complexity(function)
                if decisions > 10:
                    violations.append(f'{path.name}:{function.name} = {decisions}')
    if violations:
        pytest.fail('\n'.join(violations))


# Mutations compile in memory; the real source, hooks and history stay intact.
MUTATIONS = [
    (preview_publish_gate, 'authorize', '_check_evidence_blob(args, raw)',
     '_check_confirmation(args)', 'authorization'),
    (preview_candidate, 'installed_matches', '_check_installed_boundaries(root)',
     '_check_installed_links(root, links)', 'installed'),
    (preview_publish_gate, 'validate_tier3', '_check_tier3_binding(cell, entry, candidate)',
     'validate_candidate_runs(evidence, status, candidate, archives[status.platform])', 'tier3'),
    (preview_publish_gate, 'validate_candidate_runs', '_check_candidate_host(status, env)',
     '_check_candidate_identity(evidence, status, candidate, archive, attempt, env)', 'execution'),
    (preview_provenance, 'ledger_delta', '_check_builder_delta(source, builder, git)',
     '_check_builder_ledger_modes(source, builder, git)', 'ledger'),
    (preview_provenance, 'publication_dispatch',
     '_check_evidence_addition(source, approval, dispatch, path, git)',
     '_check_publication_ledgers(source, ledger, dispatch, git)', 'publication'),
]


@pytest.mark.parametrize('module,function,first,second,seam', MUTATIONS,
                         ids=[row[1] for row in MUTATIONS])
@pytest.mark.parametrize('mutation', ['swap', 'drop'])
def test_characterization_detects_order_and_missing_checks(
        module, function, first, second, seam, mutation, monkeypatch, request, tmp_path):
    source = Path(module.__file__).read_text()
    first = next(line for line in source.splitlines() if line.strip() == first) + '\n'
    second = next(line for line in source.splitlines() if line.strip() == second) + '\n'
    if source.count(first) != 1 or source.count(second) != 1:
        pytest.fail('mutation must target exactly one policy call')
    changed = source.replace(first, first[:len(first) - len(first.lstrip())] + 'pass\n') if mutation == 'drop' else (
        source.replace(first, '__SWAP__').replace(second, first).replace('__SWAP__', second))
    namespace = dict(module.__dict__)
    # Only repository-owned source and literal mutations above are executed.
    exec(compile(changed, '<policy mutation>', 'exec'), namespace)  # nosec B102
    monkeypatch.setattr(module, function, namespace[function])
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        if seam == 'authorization':
            policy.test_authorization_first_refusal(
                request.getfixturevalue('authorization'), monkeypatch, 0, mutation == 'swap')
        elif seam == 'installed':
            policy.test_installed_payload_first_refusal(tmp_path, 1, mutation == 'swap')
        elif seam == 'tier3':
            policy.test_tier3_first_refusal(monkeypatch, 4, mutation == 'swap')
        elif seam == 'execution':
            policy.test_candidate_execution_first_refusal(
                request.getfixturevalue('candidate_execution'), 3, mutation == 'swap')
        elif seam == 'ledger':
            policy.test_ledger_first_refusal('delta',
                'builder/source delta must contain only the qualification ledger', mutation == 'swap')
        else:
            policy.test_publication_history_first_refusal('addition',
                'authorized evidence must be a new addition absent at C and E parent', mutation == 'swap')


@pytest.fixture
def authorization(tmp_path, monkeypatch):
    return policy.authorization.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def candidate_execution():
    return policy.candidate_execution.__wrapped__()
