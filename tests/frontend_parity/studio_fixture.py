"""Ollama-shaped replies for local M4 checks. Never reads real chat content."""
from pathlib import Path
import json
import os
import time

TIMELINE = (Path(__file__).resolve().parents[2] /
            'app/backend/tests/fixtures/teaching/timeline.txt').read_text(encoding='utf8')


def fixture_reply(payload, server):
    if 'M4_SLOW_TRIAL' in json.dumps(payload.get('messages')):
        time.sleep(4)
        return 'delayed'
    kind = (payload.get('format') or {}).get('title')
    if kind in ('GuidedPlan', 'TeachingPlan'):
        return json.dumps(dict(
            title="案件时间轴", audience="法律学习者", goal="按日期整理事件", materials="日期和事件",
            steps="填写日期和事件，新增后排序，可编辑和删除。", feedback="核对排序结果", result="事件列表",
            mode="case" if os.environ.get("M45_EXERCISE") == "1" else "custom", requirements=[], questions=[], limitations=[], public_knowledge=False
        ), ensure_ascii=False)
    if os.environ.get("M45_EXERCISE") == "1":
        return json.dumps(dict(spec=dict(name="新名称", role="老师", instructions="按顺序追问", description="合成示例", response_style="简练", use_public_knowledge_default=False),summary="按要求修改", assumptions=[], limitations=[]),ensure_ascii=False)
    if kind == 'StyleEdit':
        return json.dumps(dict(rules=[dict(selector='h1', property='color', value='#315bd7')],summary='修改标题颜色'))
    if payload.get('options', {}).get('num_predict', 0) < 1500 or kind:
        return None
    n = server.attempt = getattr(server, 'attempt', 0) + 1
    print(f'FIXTURE file attempt {n}', flush=True)
    header, script = TIMELINE.split('<<<FILE script.js>>>')
    if n == 1:
        return header
    if n == 2:
        return '<<<FILE script.js>>>\n' + script.replace('function render() {', 'function render() { throw new Error("fixture");')
    if n == 3:
        return '<<<FILE script.js>>>' + script
    if n == 4:
        return TIMELINE.replace('function render() {', 'function render( {')
    return '<<<FILE script.js>>>\nfunction render( {\n<<<END>>>'
