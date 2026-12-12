"""Write only the authorized preview formula; never touches stable acq."""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

from .preview_tools import executable


def preflight(formula: Path) -> dict:
    content = formula.read_bytes()
    if not content.startswith(b'class AcqPython < Formula\n'):
        raise ValueError('wrong formula identity')
    endpoint = 'repos/GSA-TTS/homebrew-tap/contents/Formula/acq-python.rb'
    result = subprocess.run([executable('gh'), 'api', '--include', endpoint], capture_output=True, text=True,
                            check=False, timeout=60)
    sha = None
    if result.returncode == 0:
        body = result.stdout.split('\n\n', 1)[1]
        existing = json.loads(body)
        sha = existing['sha']
        if existing.get('path') != 'Formula/acq-python.rb' or not re.fullmatch(r'[0-9a-f]{40}', sha):
            raise ValueError('existing formula identity/SHA mismatch')
    elif re.findall(r'^HTTP/\S+ (\d{3})\b', result.stdout, re.MULTILINE) != ['404']:
        raise ValueError('cannot inspect existing preview formula')
    request = {'message': 'feat(preview): update explicitly authorized python preview',
               'content': base64.b64encode(content).decode('ascii')}
    if sha:
        request['sha'] = sha
    return request


def publish(formula: Path) -> None:
    request = preflight(formula)
    endpoint = 'repos/GSA-TTS/homebrew-tap/contents/Formula/acq-python.rb'
    # Contents API uses the current blob SHA as an optimistic update guard.
    subprocess.run([executable('gh'), 'api', '--method', 'PUT', endpoint, '--input', '-'],
                   input=json.dumps(request), text=True, stdout=subprocess.DEVNULL, check=True, timeout=60)


if __name__ == '__main__':
    try:
        publish(Path(sys.argv[1]))
    except (ValueError, OSError, IndexError, KeyError, subprocess.SubprocessError) as exc:
        print(f'preview tap publication failed: {exc}', file=sys.stderr)
        raise SystemExit(1) from None
