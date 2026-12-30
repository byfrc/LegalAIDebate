"""Separate follow-up experiment. Keep initial generation/failure traces immutable."""
import asyncio
import json
import re
from unittest.mock import patch
from local_model import OUT, TASKS, configure, request, run, tb

HINTS = {
    "civil": "只声明一项操作，id 和 kind 均为 generate_text。按钮脚本仅调用 window.agentAction('generate_text',{prompt:'讲解法条',context:term})。左侧输入 id=term，按钮 id=explain，右侧可编辑 textarea id=result。不要调用保存或导出操作。",
    "graph": "纯前端，清单三个数组为空，不调用任何 SDK，也无需保存。节点 id=a 和 b，连线 id=line。用 mousedown、mousemove、mouseup 拖动节点，实时调整线长和角度。点击 id=loan 的借贷按钮将责任写入 id=detail。",
    "notes": "清单只声明两项，id 和 kind 分别都使用 save_record 和 list_records。data_fields=[{\"key\":\"title\",\"label\":\"错题\"}]。输入 id=note，保存按钮 id=save，读取按钮 id=load，列表 id=items。仅用 window.agentAction('save_record',{data:{title:note.value}}) 与 window.agentAction('list_records',{})，读取返回的 records 数组中每项 data.title。",
    "report": "清单仅两项，id 和 kind 分别都为 generate_text 和 export_text。输入 id=term，生成按钮 id=explain，输出可编辑 textarea id=result，导出按钮 id=export。仅用 window.agentAction('generate_text',{prompt:'分析',context:term.value}) 和 window.agentAction('export_text',{content:result.value,filename:'报告.txt'})。",
    "quiz": "题库恰好两道题，不得添加第三题。第一题为正确，第二题为错误。id 分别为 btn-correct、btn-wrong、btn-next、btn-retry。最终分数元素 id=final-score，点重练清零。纯前端，无 SDK 调用。",
}


async def main():
    configure()
    original = tb._validate_files

    def inspect(files,prompt):
        try:
            return original(files,prompt)
        except tb.BuildIssue as e:
            if e.reason=='bridge.kind_mismatch':
                caps = json.loads(files['manifest.json']).get('capabilities',[])
                print("declared", [(c.get('id'),c.get('kind')) for c in caps if isinstance(c,dict)],
                      "calls",re.findall(r"""agentSDK\.(\w+)\(\s*['"]([a-z0-9_]+)['"]""",files['script.js']),flush=True)
            raise

    with patch.object(tb, '_validate_files', inspect):
        for name,hint in HINTS.items():
            key='explicit_'+name
            if (OUT/(key+'.trace')).exists():
                continue
            payload=request(name,TASKS[name])
            payload.plan.steps=hint
            await run(key,payload)

if __name__=='__main__':
    asyncio.run(main())
