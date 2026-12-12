"""Generate preview-only, version/hash-bound installers before acceptance."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .release_candidate import ROOT, digest, identity


def generate(dist: Path, version: str, source: str) -> None:
    identity(version, source)
    spec = json.loads((ROOT / 'installer/assets.json').read_text())
    hashes = {p['archive']: digest(dist / p['archive']) for p in spec['platforms'].values()}
    sh = (ROOT / 'install.sh').read_text()
    sh = sh.replace('acq_channel="${ACQ_INSTALL_CHANNEL-bash}"',
                    'acq_channel="${ACQ_INSTALL_CHANNEL-python}"', 1)
    sh = sh.replace('acq_scan_channel "$@"',
                    'acq_scan_channel "$@"\n[ "$acq_channel" = python ] || { echo "Python release installer requires channel python" >&2; exit 2; }', 1)
    sh = sh.replace('DEFAULT_VERSION="0.1.0"', f'DEFAULT_VERSION="{version}"', 1)
    sh = sh.replace('VERSION_GIVEN="${ACQ_INSTALL_VERSION+1}"', 'VERSION_GIVEN=1', 1)
    cases = '\n'.join(f'  {name}) embedded="{sha}" ;;' for name, sha in sorted(hashes.items()))
    check = f'''[ "$VERSION" = "{version}" ] || die "installer is bound to {version}; fetch that version's installer"
case "$ARCHIVE" in
{cases}
  *) die "unsupported release archive" ;;
esac
[ "$actual" = "$embedded" ] || die "embedded archive hash mismatch"
'''
    sh = sh.replace('ok "  verified $ARCHIVE (sha256 $actual)"',
                    check + 'ok "  verified $ARCHIVE (sha256 $actual)"', 1)
    (dist / 'install.sh').write_text(sh)
    ps = (ROOT / 'install.ps1').read_text()
    ps = ps.replace('[string]$Version = "4.3.0"', f'[string]$Version = "{version}"', 1)
    ps = ps.replace("else { 'bash' }", "else { 'python' }", 1)
    ps = ps.replace("-not $PSBoundParameters.ContainsKey('Version') -or ", '', 1)
    ps = ps.replace("if ($Channel -ceq 'bash') {", "if ($Channel -ceq 'bash') {\n    throw 'Python release installer requires channel python'", 1)
    target = '        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()'
    # The same expression occurs in the historical stable function. Only the
    # preview body is changed; supplier wheelhouse comparisons remain intact.
    split = ps.index('$SumsName = "SHA256SUMS"')
    head, preview = ps[:split], ps[split:]
    pin = f'''        if ($Version -cne '{version}') {{ throw 'Installer version mismatch' }}
        if ($actual -cne '{hashes['acq-windows-x64.zip']}') {{ throw 'Embedded archive hash mismatch' }}'''
    if preview.count(target) != 1:
        raise ValueError('preview checksum insertion point changed')
    ps = head + preview.replace(target, target + '\n' + pin, 1)
    (dist / 'install.ps1').write_text(ps)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--source', required=True)
    args = parser.parse_args()
    generate(args.dist, args.version, args.source)
