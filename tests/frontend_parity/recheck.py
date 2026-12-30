"""Use the actual preview result code where possible. Keep guided follow-ups separate."""
import asyncio
import json
from constrained import HINTS
from local_model import OUT, TASKS, configure, request, run, tb
from app.agent_spec import WorkspacePage


async def main():
    configure()
    report=(OUT.parent/'preview-macos.txt').read_text(encoding='utf8')
    if report!=(OUT.parent/'preview-chrome.txt').read_text(encoding='utf8'):
        raise ValueError("Investigate cross-host differences before rechecking")
    cases = [
        ('explicit_civil','civil','runtime_civil',None),
        ('manifest_notes','notes','guided_notes',
         "只改读取逻辑。list_records 的返回对象是 {records:[{record_id:'...',data:{title:'错题'}}]}。必须遍历 result.records，不能遍历 result。"),
        ('explicit_civil','civil','guided_civil',
         "调用 window.agentSDK.run 前不要禁用按钮。直接用 addEventListener 和 async，"
         "在 try 中使用 window.agentAction('generate_text',{prompt:'讲解',context:term})，finally 恢复按钮。"),
    ]
    for source,name,label,extra in cases:
        if (OUT/(label+'.trace')).exists():
            continue
        state=dict(line.split() for line in report.splitlines()).get(source)
        if state not in ('audit-result-state','audit-ok-state'):
            continue
        page=WorkspacePage.model_validate_json((OUT/(source+'.json')).read_text(encoding='utf8'))
        payload=request(name,TASKS[name])
        payload.plan.steps=HINTS[name]
        if extra:
            # Explicit instruction, not the production auto-repair path.
            payload.plan.steps+=' '+extra
        elif state!='audit-result-state':
            continue
        probe=tb.ProbeRetry(workspace=page,issue='result')
        payload=payload.model_copy(update={'probe':probe,'repair_round':1})
        await run(label,payload)
        path=OUT/(label+'.json')
        if path.exists():
            after=WorkspacePage.model_validate_json(path.read_text(encoding='utf8'))
            assert (page.entry_html,page.styles_css,page.capabilities)==(after.entry_html,after.styles_css,after.capabilities)
            print(label,'protected markup, style and capabilities unchanged',flush=True)


if __name__=='__main__':
    asyncio.run(main())
