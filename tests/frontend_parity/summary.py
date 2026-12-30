"""Validate finished lab runs and retain aggregate metrics, not prompt text or account state."""
import csv
import json
import math
import statistics
from pathlib import Path

from baseline import DIST

ROOT = DIST / 'm12'


def stats(values):
    values = sorted(values)
    return dict(min=round(min(values),2),median=round(statistics.median(values),2),
                p95=round(values[math.ceil(len(values)*0.95)-1],2),max=round(max(values),2))


def soak():
    rows = list(csv.DictReader((ROOT/'soak.csv').open()))
    assert [int(row['step']) for row in rows] == list(range(101)), 'incomplete lifecycle test'
    assert int(rows[-1]['elapsed_ms']) >= 1800000
    assert 'PASS 100 switches' in (ROOT/'soak.log').read_text(encoding='utf8')
    assert all(int(row['operations']) == min(i//5+1,20)*7 for i,row in enumerate(rows))
    assert sum(r['stream']=='true' for r in rows)==20
    assert int(rows[-1]['retired_alive'])==0, 'retired views remain'
    rss = [int(row['rss_bytes'])/1048576 for row in rows]
    cpu = [float(row['cpu_pct']) for row in csv.DictReader((ROOT/'host.csv').open())]
    return dict(seconds=int(rows[-1]['elapsed_ms'])/1000, samples=len(rows),
                host_rss_mib=stats(rss), first10=stats(rss[:10]), last10=stats(rss[-10:]),
                host_cpu_pct=stats(cpu), cpu_samples=len(cpu),
                load_and_interaction_ms=stats([int(r['load_ms']) for r in rows]),
                max_retired_on_change=max(int(r['retired_alive']) for r in rows),
                retired_at_end=int(rows[-1]['retired_alive']), operations=int(rows[-1]['operations']))


def preview():
    def read(name):
        rows=(ROOT/f'preview-{name}.txt').read_text(encoding='utf8').splitlines()
        data=dict(line.split() for line in rows)
        assert len(data)==len(rows)>0
        return data
    mac,chrome=read('macos'),read('chrome')
    assert mac==chrome, 'native and Chrome results differ'
    assert set(mac)=={f.stem for f in (ROOT/'model').glob('*.json')}
    return mac


def model():
    data={}
    for path in sorted((ROOT/'model').glob('*.trace')):
        results=json.loads(path.read_text(encoding='utf8'))
        data[path.stem]=dict(attempts=len(results), seconds=round(sum(e['seconds'] for e in results),2),
                             outcomes=[e.get('reason',e['result']) for e in results])
    assert len(data)>=15
    return data


if __name__=='__main__':
    report=dict(soak=soak(),preview=preview(),generation=model())
    (ROOT/'validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report['soak'],indent=2))
