"""Test prompt-only examples in an isolated process. Do not inject permissions into output."""
import asyncio
import json
from unittest.mock import patch
from constrained import HINTS
from local_model import configure, request, run, tb, OUT, TASKS

EXAMPLES = {
    'notes': [('save_record','保存错题'),('list_records','读取错题')],
    'report':[('generate_text','分析案例'),('export_text','导出报告')],
}

async def main():
    configure()
    for name,kinds in EXAMPLES.items():
        label='manifest_'+name
        if (OUT/(label+'.trace')).exists():
            continue
        payload=request(name,TASKS[name])
        payload.plan.steps=HINTS[name]
        demo = dict(capabilities=[dict(id=k,kind=k,label=v) for k,v in kinds],
                    data_fields=[dict(key="title",label="错题")] if name=="notes" else [],
                    required_capabilities=[],summary=payload.plan.title)
        with patch.dict(tb.tf.SECTIONS, {tb.tf.MANIFEST:json.dumps(demo,ensure_ascii=False)}):
            await run(label,payload)

if __name__=='__main__':
    asyncio.run(main())
