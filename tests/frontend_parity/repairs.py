"""Controlled faults in a public fixture, repaired by local inference only."""
import asyncio
import json
from local_model import OUT, TASKS, configure, request, run, tb
from app import teaching_files as tf
from app.providers import Completion
from app.studio_edits import BuildIssue
from test_teaching_files import CIVIL


def candidates():
    original = {}
    tf.read_files(Completion(CIVIL, 'fixture'), list(tf.LIMITS), original)
    target = '调用 generate_text，清单 ID 为 explain，保留原有的按钮和可编辑结果框。'
    payload = request('民法概念', TASKS['civil'] + target)
    tb._validate_files(original.copy(), payload.prompt)
    js = original[tf.JS]
    mutations = {
        'syntax': (tf.JS, 'const broken = ;\n' + js, 'script'),
        'control': (tf.JS, js.replace('button.onclick', 'const unused'), 'control'),
        'output': (tf.JS, js.replace('document.getElementById("result").value = r.text;', 'void r.text;'), 'result'),
        'width': (tf.CSS, original[tf.CSS]+'\nmain { min-width: 1400px }', 'overflow'),
        'binding': (tf.JS, js.replace('agentAction("explain"', 'agentAction("missing"'), 'script'),
        'blank': (tf.JS, js.replace('!term || ', ''), 'blank'),
        'retry': (tf.JS, js.replace('button.disabled = false;', 'button.disabled = true;'), 'retain'),
    }
    for name, (file, value, probe) in mutations.items():
        files = {**original, file:value}
        assert files != original
        try:
            page, _ = tb._validate_files(files, payload.prompt)
        except BuildIssue as issue:
            retry = tb._retry(files,issue)
            if not retry or retry.targets != [file]:
                raise RuntimeError((name, issue.reason, retry))
            token = tf.remember('m12',payload,retry)['token']
            repair = payload.model_copy(update={'resume':token, 'repair_round':1})
            diagnosis = issue.reason
        else:
            # Explicit injection of a known probe code. Replay both sides separately.
            (OUT/('before_'+name+'.json')).write_text(page.model_dump_json(),encoding='utf8')
            repair = payload.model_copy(update={'probe':tb.ProbeRetry(workspace=page,issue=probe), 'repair_round':1})
            diagnosis = 'injected.'+probe
        print(name, diagnosis, flush=True)
        yield name, repair, file, original


async def main():
    configure()
    for name, payload, target, original in candidates():
        label = 'repair_' + name
        if not (OUT/(label+'.trace')).exists():
            await run(label, payload)
        tested = OUT/(label+'.json')
        if tested.exists():
            after = json.loads(tested.read_text(encoding='utf8'))
            files = {f['path']:f['content'] for f in after['files']}
            assert all(files[k]==original[k] for k in (tf.JS,tf.HTML,tf.CSS) if k!=target)
            caps = json.loads(original[tf.MANIFEST])['capabilities']
            assert [(c['kind'], c['id']) for c in after['capabilities']] == [(c['kind'], c['id']) for c in caps]
            print(label, 'protected files and capability IDs unchanged',flush=True)


if __name__=='__main__':
    asyncio.run(main())
