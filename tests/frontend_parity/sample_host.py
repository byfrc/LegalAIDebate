"""Sample only the indicated macOS Lab process. No window titles or other processes."""
import subprocess
import sys
import time
from pathlib import Path

pid = str(int(sys.argv[1]))
start = time.monotonic()
out = Path('dist/m12/host.csv')
with out.open('x',encoding='ascii') as log:
    print('elapsed_s,rss_kb,cpu_pct,cpu_time', file=log)
    while time.monotonic() - start < 1900:
        row = subprocess.run(['ps','-p',pid,'-o','rss=,%cpu=,time=,comm='],capture_output=True,text=True)
        fields = row.stdout.strip().split(None,3)
        if len(fields)!=4 or not fields[3].endswith('/LegalAI-Lab.app/Contents/MacOS/Lab'):
            break
        print(round(time.monotonic()-start,2), *fields[:3],sep=',',file=log,flush=True)
        time.sleep(2)
