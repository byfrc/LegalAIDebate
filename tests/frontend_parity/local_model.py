"""Generate independent local candidates via the production file validator. No account or cloud."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from baseline import ROOT, DIST

sys.path.insert(0, str(ROOT / 'app/backend/tests'))
from test_api_security import settings
from app import teaching_builder as tb
from app.studio_edits import BuildIssue

OUT = DIST / 'm12' / 'model'
TASKS = {
    "civil": "民法概念讲解，左栏文本输入，点击讲解后调用 generate_text，右栏显示返回的法条和解释。输入、提交按钮、结果分别标注 data-agent-input、data-agent-submit、data-agent-result。空输入不请求，防止重复提交，失败保留输入。",
    "timeline": "案件时间轴。两个字段为日期和事件，新增按钮添加，按日期从早到晚排序，每条可编辑、保存、删除。仅本页内存。",
    "court": "模拟法庭，按法官、原告、被告次序切换三种角色，显示当前角色、发言框、提交按钮和累计发言记录，提交自动轮转。本地交互。",
    "quiz": "法学闯关，连续两道判断题，点击正确或错误立即反馈并累计得分，可下一题，结束显示总分，可重练。本地交互。",
    "evidence": "证据分类练习，显示一份材料，让学生选择直接证据或间接证据，点击选项立即显示对错和解析，支持重练。本地交互。",
    "graph": "法律关系图，用可拖动的两个方框表示甲和乙，之间用随位置变化的连线表示借贷。点借贷按钮显示双方责任。用普通 HTML 和 CSS，不用外部库。",
    "notes": "错题本，输入错题，点击保存用 save_record 持久保存，使用 list_records 读取并展示历史列表。有标题字段 title。不要用浏览器存储。",
    "report": "案例分析报告，输入案情，点击生成调用 generate_text 获得详细分析，展示返回文字，点击导出调用 export_text 下载全文。标注 data-agent-input、data-agent-submit、data-agent-result，防止重复请求。",
}

def request(name, prompt):
    plan = tb.starter().model_copy(update=dict(mode='custom',title=name,goal=prompt,steps=prompt,
        result="可直接使用的中文交互页面。",materials="仅使用虚构课堂案例。",feedback="用简短提示展示结果。"))
    return tb.BuildRequest(plan=plan, prompt=prompt,repair_round=0)


async def run(name, payload):
    results = []
    dest = OUT / (name+'.json')
    if dest.exists():
        raise FileExistsError(dest)
    for attempt in range(4):
        start = time.monotonic()
        event = dict(attempt=attempt)
        try:
            page, _, model = await tb.custom_page(settings, payload, [], 'm12')
            assert model == settings.ollama_model
            dest.write_text(page.model_dump_json(), encoding='utf8')
            event.update(result='static-ok',model=model)
        except BuildIssue as e:
            event.update(result=e.code,reason=e.reason,file=e.file)
            if e.recovery:
                payload = payload.model_copy(update=dict(resume=e.recovery['token'],repair_round=attempt+1,probe=None))
        except Exception as e:
            event.update(result=type(e).__name__)
        event.update(seconds=round(time.monotonic()-start,2))
        print(name, event, flush=True)
        results.append(event)
        (OUT / (name+'.trace')).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
        if dest.exists() or not payload.resume or any(r.get('reason')==event.get('reason') for r in results[:-1]):
            break


def configure():
    OUT.mkdir(parents=True, exist_ok=True)
    settings.model_provider='ollama'
    settings.ollama_base_url='http://127.0.0.1:11434'
    settings.ollama_model='gemma4:12b'
    settings.ollama_num_ctx=16384
    settings.ollama_think=False
    os.environ['NO_PROXY']='localhost,127.0.0.1'


async def main():
    configure()
    for name,prompt in TASKS.items():
        if not (OUT/(name+'.trace')).exists():
            await run(name,request(name,prompt))


if __name__=='__main__':
    asyncio.run(main())
