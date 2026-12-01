"""Write only the authorized preview formula; never touches stable acq."""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

from .preview_tools import executable


def publish(formula: Path) -> None:
    endpoint = 'repos/GSA-TTS/homebrew-tap/contents/Formula/acq-python.rb'
    result = subprocess.run([executable('gh'), 'api', '--include', endpoint], capture_output=True, text=True,
                            check=False, timeout=60)
    sha = None
    if result.returncode == 0:
        body = result.stdout.split('\n\n', 1)[1]
        sha = json.loads(body)['sha']
    elif 'HTTP/2.0 404' not in result.stdout and 'HTTP/1.1 404' not in result.stdout:
        raise ValueError('cannot inspect existing preview formula')
    content = formula.read_bytes()
    if not content.startswith(b'class AcqPython < Formula\n'):
        raise ValueError('wrong formula identity')
    request = {'message': 'feat(preview): update explicitly authorized python preview',
               'content': base64.b64encode(content).decode('ascii')}
    if sha:
        request['sha'] = sha
    # Contents API uses the current blob SHA as an optimistic update guard.
    subprocess.run([executable('gh'), 'api', '--method', 'PUT', endpoint, '--input', '-'],
                   input=json.dumps(request), text=True, stdout=subprocess.DEVNULL, check=True, timeout=60)


if __name__ == '__main__':
    try:
        publish(Path(sys.argv[1]))
    except (ValueError, OSError, IndexError, KeyError, subprocess.CalledProcessError) as exc:
        print(f'preview tap publication failed: {exc}', file=sys.stderr)
        raise SystemExit(1) from None
