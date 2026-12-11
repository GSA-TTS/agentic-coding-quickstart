"""Generate offline preview routes from already frozen bytes; no package rebuild."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path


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
    libexec.install Dir["*", ".[!.]*"]
    (libexec/".acq-python-preview-receipt").write "channel=python\\n"
    bin.install_symlink libexec/"acq-python"
  end
  test do
    assert_match "python", shell_output("#{bin}/acq-python version --json")
  end
end
'''


def generate(dist: Path, out: Path, manifest: dict) -> None:
    out.mkdir()  # Refuse even an empty pre-existing route directory.
    (out / 'acq-python.rb').write_text(formula(manifest), encoding='utf-8')
    shutil.copyfile(Path(__file__).resolve().parent / 'preview-npm-install.cjs',
                    out / 'preview-npm-install.cjs')
    name = manifest['npm']['tarball']
    seal = {'preview_manifest_sha256': hashlib.sha256((dist / 'preview-manifest.json').read_bytes()).hexdigest(),
            'npm': {**manifest['npm'], 'sha256': manifest['assets'][name]},
            'assets': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(out.iterdir()) if p.is_file()}}
    (out / 'route-manifest.json').write_text(json.dumps(seal, indent=2, sort_keys=True) + '\n')
