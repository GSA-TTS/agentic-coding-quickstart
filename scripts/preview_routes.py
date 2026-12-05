"""Generate offline preview route artifacts without registry or tap writes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .preview_packaging import bundle
from .preview_tools import executable


def formula(manifest: dict) -> str:
    base = 'https://github.com/GSA-TTS/agentic-coding-quickstart/releases/download'
    version = manifest['version']
    text = f'''class AcqPython < Formula
  desc "Opt-in acq Python preview; Bash acq remains separate"
  homepage "https://github.com/GSA-TTS/agentic-coding-quickstart"
  version "{version}"
  license "CC0-1.0"
'''
    for os_name, platforms in [('macos', [('arm', 'macos-arm64')]),
                               ('linux', [('arm', 'linux-aarch64'), ('intel', 'linux-x86_64')])]:
        text += f'  on_{os_name} do\n'
        for arch, platform in platforms:
            name = f'acq-{platform}.tar.gz'
            text += (f'    on_{arch} do\n'
                     f'      url "{base}/v{version}/{name}"\n'
                     f'      sha256 "{manifest["assets"][name]}"\n'
                     '    end\n')
        text += '  end\n'
    return text + '''  def install
    libexec.install Dir["*", ".[^.]*"]
    bin.install_symlink libexec/"acq-python"
  end
  test do
    assert_match "python", shell_output("#{bin}/acq-python version --json")
  end
end
'''


def generate(dist: Path, out: Path, manifest: dict) -> None:
    out.mkdir()  # Refuse a prior route/version directory, even if empty.
    (out / 'acq-python.rb').write_text(formula(manifest), encoding='utf-8')
    npm = out / 'npm'
    npm.mkdir()
    shutil.copytree(dist, npm / 'assets')
    package = {
        'name': '@gsa-tts/agentic-coding-quickstart', 'version': manifest['version'],
        'description': 'Explicit Python preview; replaces the global Bash npm package',
        'license': 'CC0-1.0', 'bin': {'acq-python': 'launch.cjs'},
        'files': ['assets/', 'launch.cjs', 'install.cjs', 'provenance.cjs', 'provenance.bundle', 'README.md'],
        'scripts': {'postinstall': 'node install.cjs'},
        'private': True,
        'os': ['darwin', 'linux', 'win32'], 'cpu': ['x64', 'arm64'],
    }
    (npm / 'package.json').write_text(json.dumps(package, indent=2) + '\n')
    scripts = Path(__file__).resolve().parent / 'preview-npm'
    for name in ('launch.cjs', 'install.cjs', 'provenance.cjs'):
        shutil.copyfile(scripts / name, npm / name)
        (npm / name).chmod(0o755)
    if manifest['ledger_only_delta']:
        from .preview_publisher import ROOT
        # Include complete history in a self-contained bundle, without source ref writes.
        provenance_bundle(ROOT, npm / 'provenance.bundle', manifest['builder_revision'])
    (npm / 'README.md').write_text(
        '# Python preview (opt-in)\n\n'
        'Use the release preview-npm-install.cjs guard with a NEW separate npm prefix\n'
        'and the recorded full packaging SHA; it refuses an existing stable prefix.\n'
        'Do not run bare npm install into your stable prefix. npm cannot enforce\n'
        'this coexistence contract after it starts replacing a same-name package.\n'
        'Only acq-python is exposed. Never reuse the stable Bash npm prefix.\n'
        'Record your stable source SHA/prefix and the packaging commit before installing.\n'
        'Back out with npm uninstall --global --prefix PREVIEW_PREFIX\n'
        '@gsa-tts/agentic-coding-quickstart; preserve modified preview data first.\n'
        'The stable Bash prefix is untouched. Use the recorded packaging SHA to\n'
        'return to a previous preview, not a mutable branch or tag.\n'
        'Installation uses the bundled offline assets; no mutable downloads.\n'
        'Preview configuration changes are not automatically reverted.\n'
    )
    shutil.copyfile(Path(__file__).resolve().parent / 'preview-npm-install.cjs',
                    out / 'preview-npm-install.cjs')
    bundle(npm, out, manifest)
    seal = {'preview_manifest_sha256': hashlib.sha256((dist / 'preview-manifest.json').read_bytes()).hexdigest(),
            'assets': {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(out.rglob('*')) if p.is_file()}}
    (out / 'route-manifest.json').write_text(json.dumps(seal, indent=2, sort_keys=True) + '\n')


def provenance_bundle(source: Path, output: Path, builder: str) -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env['GIT_GRAFT_FILE'] = os.devnull
    with tempfile.TemporaryDirectory(prefix='.provenance-', dir=output.parent) as directory:
        for args in (['init', '--bare', '-q'],
                     ['fetch', '--no-tags', str(source), f'{builder}:refs/heads/builder'],
                     ['bundle', 'create', str(output.resolve()), '--all']):
            subprocess.run([executable('git'), '--no-replace-objects', '-C', directory, *args],
                           env=env, check=True, timeout=120)
