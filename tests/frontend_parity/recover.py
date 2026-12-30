"""Kill only our own isolated test child after the WKWebView verifies its write."""
import json
import os
import subprocess
import time
from pathlib import Path

from baseline import ROOT, DIST


def main():
    config = Path(os.environ['LAD_LAB'])
    data = json.loads(config.read_text(encoding='utf8'))
    assert not data['local'] and os.environ.get('LAD_PORTABLE') == '1'
    app = DIST / 'm12/Audit.app/Contents/MacOS/Lab'
    marker = config.with_suffix('.ready')
    for count in range(11):
        marker.unlink(missing_ok=True)
        data['recovery'] = count
        config.write_text(json.dumps(data),encoding='utf8')
        with subprocess.Popen([app], cwd=ROOT, env=dict(os.environ,LAD_AUTO='1',LAD_RECOVER='1')) as child:
            try:
                for _ in range(300):
                    if marker.exists() and marker.read_text() == str(count):
                        break
                    if child.poll() is not None:
                        raise RuntimeError(f"Recovery child quit early at {count}")
                    time.sleep(.05)
                else:
                    raise RuntimeError(f"Recovery timeout at {count}")
                if count < 10:
                    child.kill()
                    assert child.wait(timeout=5) < 0
                else:
                    assert child.wait(timeout=5) == 0
                print(f"Verified {count} previous records, isolated launch {count+1}",flush=True)
            finally:
                if child.poll() is None:
                    child.kill()
    print('PASS 10 interrupted clients, 11 authenticated launches, all records recovered')


if __name__=='__main__':
    main()
