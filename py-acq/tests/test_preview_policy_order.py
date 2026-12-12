"""Characterize first-refusal messages at publication policy boundaries."""

import copy
import hashlib
import io
import json
import tarfile
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from qualification.model import canonical_transcript_bytes
from scripts import preview_candidate as installed
from scripts import preview_provenance as provenance
from scripts import preview_publish_gate as gate


def assert_refusal(call, message):
    with pytest.raises(ValueError) as error:
        call()
    if str(error.value) != message:
        pytest.fail(f'expected {message!r}, observed {str(error.value)!r}')


@pytest.fixture
def authorization(tmp_path, monkeypatch):
    args = SimpleNamespace(version='5.0.0-rc.1', source_sha='a' * 40,
        confirmation='publish 5.0.0-rc.1', manifest_sha256='b' * 64,
        dist=tmp_path, routes=tmp_path / 'routes', evidence=tmp_path / 'evidence', ledger=None)
    args.routes.mkdir()
    evidence = {'source_sha': args.source_sha, 'manifest_sha256': 'b' * 64,
                'routes_sha256': 'c' * 64, 'signing_policy': 'attestation-only'}
    candidate = {'npm': {'tarball': 'npm.tgz'}, 'assets': {'npm.tgz': 'd' * 64}}
    seal = {'preview_manifest_sha256': 'b' * 64,
            'npm': {'tarball': 'npm.tgz', 'sha256': 'd' * 64}, 'assets': {'asset': 'e' * 64}}
    (args.routes / 'asset').write_text('asset')
    env = {'PREVIEW_AUTHORIZED_MANIFEST_SHA256': 'b' * 64,
           'PREVIEW_AUTHORIZED_ROUTES_SHA256': 'c' * 64,
           'PREVIEW_AUTHORIZED_EVIDENCE_SHA256': 'f' * 64,
           'PREVIEW_APPROVED_SIGNING_POLICY': 'attestation-only'}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(gate, 'identity', lambda *a: None)
    monkeypatch.setattr(gate, 'source_guard', lambda *a: args.evidence.read_bytes())
    monkeypatch.setattr(gate, 'verify', lambda *a: candidate)
    monkeypatch.setattr(gate, 'validate_routes', lambda *a: None)
    monkeypatch.setattr(gate, 'validate_tier3', lambda *a: None)
    monkeypatch.setattr(gate, 'digest', lambda p: {
        'route-manifest.json': 'c' * 64, 'evidence': 'f' * 64, 'asset': 'e' * 64}[p.name])
    return args, evidence, seal


AUTH_REFUSALS = [
    ('blob', 'evaluation evidence differs from the authorized Git blob'),
    ('confirmation', 'explicit version-specific publication confirmation required'),
    ('manifest', 'administrator authorization of exact frozen manifest required'),
    ('route_binding', 'route artifacts not bound to frozen preview'),
    ('npm_binding', 'npm route is not bound to the frozen tarball'),
    ('enumeration', 'route file enumeration mismatch'),
    ('asset_hash', 'route asset hash mismatch'),
    ('route_approval', 'administrator authorization of exact route manifest required'),
    ('evidence_approval', 'administrator-reviewed native evidence digest required'),
    ('evidence_identity', 'native evidence source/byte identity mismatch'),
    ('routes', 'native route refusal'),
    ('signing', 'this unsigned builder requires explicit administrator attestation-only policy'),
    ('tier3', 'Tier-3 refusal'),
]


def break_authorization(name, args, evidence, seal, monkeypatch):
    if name == 'blob':
        monkeypatch.setattr(gate, 'source_guard', lambda *a: b'wrong')
    elif name == 'confirmation':
        args.confirmation = ''
    elif name in ('manifest', 'route_approval', 'evidence_approval', 'signing'):
        key = {'manifest': 'MANIFEST_SHA256', 'route_approval': 'ROUTES_SHA256',
               'evidence_approval': 'EVIDENCE_SHA256', 'signing': 'SIGNING_POLICY'}[name]
        prefix = 'PREVIEW_APPROVED_' if name == 'signing' else 'PREVIEW_AUTHORIZED_'
        monkeypatch.setenv(prefix + key, '')
    elif name == 'route_binding':
        seal['preview_manifest_sha256'] = ''
    elif name == 'npm_binding':
        seal['npm'] = {}
    elif name == 'enumeration':
        (args.routes / 'extra').write_text('extra')
    elif name == 'asset_hash':
        seal['assets']['asset'] = ''
    elif name == 'evidence_identity':
        evidence['source_sha'] = ''
    else:
        def refuse(*a):
            raise ValueError('native route refusal' if name == 'routes' else 'Tier-3 refusal')
        monkeypatch.setattr(gate, 'validate_routes' if name == 'routes' else 'validate_tier3', refuse)


@pytest.mark.parametrize('index', range(len(AUTH_REFUSALS)))
@pytest.mark.parametrize('paired', [False, True])
def test_authorization_first_refusal(authorization, monkeypatch, index, paired):
    args, evidence, seal = authorization
    name, message = AUTH_REFUSALS[index]
    break_authorization(name, args, evidence, seal, monkeypatch)
    if paired and index + 1 < len(AUTH_REFUSALS):
        break_authorization(AUTH_REFUSALS[index + 1][0], args, evidence, seal, monkeypatch)
    args.evidence.write_text(json.dumps(evidence))
    (args.routes / 'route-manifest.json').write_text(json.dumps(seal))
    assert_refusal(lambda: gate.authorize(args), message)


@pytest.fixture
def candidate_execution():
    status = SimpleNamespace(backend='msb', platform='linux-x86_64')
    candidate = {'source_sha': 'a' * 40, 'assets': {'archive': 'b' * 64},
                 'patterns_revision': 'c' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
    evidence = {'manifest_sha256': 'd' * 64,
                'tier3': {'msb/linux-x86_64': {'backend_version': '0.7.7'}}}
    doc = {'outcome': 'PASS', 'attempts': [{'verdict': 'PASS',
        'recorded_at': datetime.now(UTC).isoformat(), 'environment': {
            'os': 'Linux', 'arch': 'x86_64', 'hypervisor': 'kvm', 'rev': 'a' * 40,
            'artifact_sha256': 'b' * 64, 'backend': 'msb', 'backend_version': '0.7.7'}}]}
    runs = {}
    for operation in ('sandbox', 'inference', 'substitution'):
        transcript = copy.deepcopy(doc)
        transcript['preview_binding'] = {'manifest_sha256': 'd' * 64, 'operation': operation,
            'patterns_revision': 'c' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
        runs[operation] = {'transcript': transcript}
    evidence['candidate_runs'] = {'msb/linux-x86_64': runs}
    return evidence, status, candidate, runs


RUN_REFUSALS = [
    ('operations', 'installed candidate sandbox/inference/substitution transcripts required'),
    ('hash', 'candidate transcript hash mismatch'),
    ('outcome', 'blocked/skipped candidate execution is not a pass'),
    ('host', 'candidate transcript native host mismatch'),
    ('identity', 'installed candidate transcript identity mismatch'),
    ('context', 'installed candidate context mismatch'),
    ('timestamp', 'native timestamp must include timezone'),
]


def break_execution(name, runs):
    doc = runs['sandbox']['transcript']
    if name == 'operations':
        del runs['substitution']
    elif name == 'outcome':
        doc['outcome'] = 'BLOCKED'
    elif name == 'host':
        doc['attempts'][0]['environment']['os'] = 'Darwin'
    elif name == 'identity':
        doc['attempts'][0]['environment']['rev'] = ''
    elif name == 'context':
        doc['preview_binding'] = {}
    elif name == 'timestamp':
        doc['attempts'][0]['recorded_at'] = '2026-12-11T00:00:00'


@pytest.mark.parametrize('index', range(len(RUN_REFUSALS)))
@pytest.mark.parametrize('paired', [False, True])
def test_candidate_execution_first_refusal(candidate_execution, index, paired):
    evidence, status, candidate, runs = candidate_execution
    name, message = RUN_REFUSALS[index]
    failures = [name]
    if paired and index + 1 < len(RUN_REFUSALS):
        failures.append(RUN_REFUSALS[index + 1][0])
    for failure in failures:
        break_execution(failure, runs)
    for record in runs.values():
        record['sha256'] = hashlib.sha256(canonical_transcript_bytes(record['transcript'])).hexdigest()
    if 'hash' in failures:
        runs['sandbox']['sha256'] = ''
    assert_refusal(lambda: gate.validate_candidate_runs(evidence, status, candidate, 'archive'), message)


TIER_REFUSALS = [
    ('mapping', 'missing exact Tier-3 cell mapping'),
    ('waiver', 'waiver does not match current approved ledger'),
    ('blocked', 'blocked Tier-3 cells forbid publication'),
    ('entry', 'qualified cell has no ledger entry'),
    ('binding', 'Tier-3 transcript is not bound to the frozen candidate bytes/context'),
    ('runs', 'candidate run refusal'),
]


@pytest.mark.parametrize('index', range(len(TIER_REFUSALS)))
@pytest.mark.parametrize('paired', [False, True])
def test_tier3_first_refusal(monkeypatch, index, paired):
    from qualification import gate as qualification_gate
    from qualification import ledger
    status = SimpleNamespace(backend='msb', platform='linux-x86_64', status='qualified', reason='fixture')
    entry = SimpleNamespace(backend_version='0.7.7', transcript_sha256='b' * 64,
                            rev='a' * 40, artifact_sha256=hashlib.sha256(b'archive').hexdigest())
    candidate = {'source_sha': 'a' * 40, 'patterns_revision': 'c' * 40,
                 'harness_revision': 'a' * 40, 'runtimes': {}}
    cell = {'status': 'PASS', 'source_sha': 'a' * 40, 'backend_version': '0.7.7',
            'transcript_sha256': 'b' * 64, **{k: candidate[k] for k in (
                'patterns_revision', 'harness_revision', 'runtimes')}}
    evidence = {'tier3': {'msb/linux-x86_64': cell}}
    monkeypatch.setattr(ledger, 'load_ledger', lambda *a: None)
    monkeypatch.setattr(qualification_gate, 'evaluate', lambda *a, **kw: [status])
    monkeypatch.setattr(gate.subprocess, 'check_output', lambda *a, **kw: b'archive')
    monkeypatch.setattr(ledger, 'latest_entry', lambda *a: entry)
    monkeypatch.setattr(gate, 'validate_candidate_runs', lambda *a: None)
    failures = [TIER_REFUSALS[index][0]]
    # Waived and blocked are mutually exclusive states; pair each with bad binding.
    if paired:
        failures.append('binding' if index in (1, 2) else TIER_REFUSALS[min(index + 1, 5)][0])
    for failure in failures:
        if failure == 'mapping':
            evidence['tier3'] = {}
        elif failure == 'waiver':
            status.status = 'waived'
        elif failure == 'blocked':
            status.status = 'blocked'
        elif failure == 'entry':
            monkeypatch.setattr(ledger, 'latest_entry', lambda *a: None)
        elif failure == 'binding':
            cell['source_sha'] = ''
        else:
            def refuse(*a):
                raise ValueError('candidate run refusal')
            monkeypatch.setattr(gate, 'validate_candidate_runs', refuse)
    assert_refusal(lambda: gate.validate_tier3(evidence, candidate, None), TIER_REFUSALS[index][1])


INSTALLED_REFUSALS = [
    ('extra', 'unexpected installed runtime/source entry'),
    ('boundary', 'installed source/runtime boundary is a symlink'),
    ('link', 'installed runtime/source symlink differs from frozen archive'),
    ('payload', 'installed payload differs from the frozen candidate'),
]


@pytest.mark.parametrize('index', range(len(INSTALLED_REFUSALS)))
@pytest.mark.parametrize('paired', [False, True])
def test_installed_payload_first_refusal(tmp_path, index, paired):
    root = tmp_path / 'installed'
    source = root / 'py-acq/src'
    source.mkdir(parents=True)
    (source / 'module').write_bytes(b'payload')
    (source / 'link').symlink_to('module')
    archive = tmp_path / 'candidate.tar.gz'
    with tarfile.open(archive, 'w:gz') as packed:
        member = tarfile.TarInfo('py-acq/src/module')
        member.size = 7
        packed.addfile(member, io.BytesIO(b'payload'))
        member = tarfile.TarInfo('py-acq/src/link')
        member.type, member.linkname = tarfile.SYMTYPE, 'module'
        packed.addfile(member)
    failures = [INSTALLED_REFUSALS[index][0]]
    if paired and index + 1 < len(INSTALLED_REFUSALS):
        failures.append('payload' if index == 0 else INSTALLED_REFUSALS[index + 1][0])
    for failure in failures:
        if failure == 'extra':
            (source / 'extra').write_text('extra')
        elif failure == 'boundary':
            # Keep traversal/payload identical, changing only the boundary type.
            source.rename(tmp_path / 'source')
            source.symlink_to(tmp_path / 'source', target_is_directory=True)
        elif failure == 'link':
            (source / 'link').unlink()
            (source / 'link').symlink_to('wrong')
        else:
            (source / 'module').write_text('wrong')
    assert_refusal(lambda: installed.installed_matches(archive, root), INSTALLED_REFUSALS[index][1])


@pytest.mark.parametrize('paired', [False, True])
@pytest.mark.parametrize('failure,message', [
    ('revision', 'invalid builder/source revision'),
    ('shallow', 'builder/source comparison requires complete history'),
    ('delta', 'builder/source delta must contain only the qualification ledger'),
    ('mode', 'builder/source ledger must remain a regular 100644 blob'),
    ('transport', 'cannot establish builder/source ledger-only ancestry'),
])
def test_ledger_first_refusal(failure, message, paired):
    failures = {failure}
    if paired:
        failures.add({'revision': 'shallow', 'shallow': 'delta', 'delta': 'mode',
                      'mode': 'transport', 'transport': 'transport'}[failure])
    def git(*args):
        if args[0] == 'rev-parse':
            return 'true' if 'shallow' in failures else 'false'
        if args[0] == 'diff':
            return 'extra\0' if 'delta' in failures else provenance.LEDGER + '\0'
        if args[0] == 'ls-tree':
            return '' if 'mode' in failures else f'100644 blob {"c" * 40}\t{provenance.LEDGER}'
        if 'transport' in failures and 'mode' not in failures:
            raise OSError('fixture transport')
        return ''
    source = '' if 'revision' in failures else 'a' * 40
    assert_refusal(lambda: provenance.ledger_delta(source, 'b' * 40, git), message)


@pytest.mark.parametrize('paired', [False, True])
@pytest.mark.parametrize('failure,message', [
    ('revision', 'invalid publication source/dispatch revision'),
    ('shallow', 'publication requires complete history'),
    ('distinct', 'candidate, evidence and ledger commits must be distinct'),
    ('delta', 'publication tree delta contains missing or unauthorized paths'),
    ('parent', 'approval/ledger requires exactly one complete parent'),
    ('addition', 'authorized evidence must be a new addition absent at C and E parent'),
    ('mode', 'publication evidence/ledger must be a regular 100644 blob'),
    ('changed', 'evidence changed after authorization'),
    ('digest', 'authorized raw-byte evidence digest mismatch'),
    ('transport', 'cannot establish complete publication approval history'),
])
def test_publication_history_first_refusal(failure, message, paired):
    order = ['revision', 'shallow', 'distinct', 'delta', 'parent', 'addition',
             'mode', 'changed', 'digest', 'transport']
    failures = {failure}
    if paired:
        failures.add('digest' if failure == 'digest' else order[min(order.index(failure) + 1, len(order) - 1)])
    source, approval, ledger, dispatch, parent = [c * 40 for c in 'abcde']
    path = 'docs/preview-approvals/5.0.0-rc.1/evidence.json'
    pins = {'approval_commit': source if 'distinct' in failures else approval,
            'ledger_commit': ledger, 'evidence_path': path,
            'evidence_sha256': '' if 'digest' in failures else hashlib.sha256(b'{}').hexdigest()}
    def git(*args):
        if args[0] == 'rev-parse':
            return 'true' if 'shallow' in failures else 'false'
        if args[0] == 'diff':
            paths = {provenance.LEDGER, path} if args[-3:-1] == (source, dispatch) else (
                {path} if args[-2] == approval else {provenance.LEDGER})
            return 'extra\0' if 'delta' in failures else ''.join(p + '\0' for p in sorted(paths))
        if args[0] == 'rev-list' and args[1] == '--parents':
            return '' if 'parent' in failures else f'{args[-1]} {parent}'
        if args[0] == 'ls-tree':
            if args[1] in (source, parent) and args[-1] == path:
                return 'present' if 'addition' in failures else ''
            blob = 'f' * 40 if 'changed' in failures and args[1] == dispatch else 'a' * 40
            return '' if 'mode' in failures else f'100644 blob {blob}\t{args[-1]}'
        return ''
    def read(*args):
        if 'transport' in failures:
            raise OSError('fixture transport')
        return b'{}'
    assert_refusal(lambda: provenance.publication_dispatch(
        '' if 'revision' in failures else source, dispatch, pins, git, read), message)
