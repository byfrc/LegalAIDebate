"""Follow-up experiments only. Never replace or count these as first attempts."""
import asyncio

import local_model as suite
from app.agent_spec import WorkspacePage

suite.OUT = suite.DIST / "m13" / "model"
CASES = [
    ("quiz", "quiz", "guided_quiz", "实测答完第二题又出现了第三题。题库长度必须是 2，第二题反馈后显示得分，重练清零。保留控件 ID。"),
    ("timeline", "timeline", "guided_timeline", "实测保存后顺序错误。点保存后读取所有行、更新原始数据、按日期升序立即重新渲染。新增删除前同步输入，保留控件 ID 和 class。"),
    ("timeline", "guided_timeline", "redraw_timeline", "上轮保存只调用了 updateData，没有重绘。必须在 saveBtn 点击回调中，紧接 updateData() 后执行 renderTimeline()。新增和删除前也调用 updateData()。"),
]


async def main():
    suite.configure()
    for task, source, label, hint in CASES:
        path = suite.OUT / (source + ".json")
        if not path.exists():
            continue
        before = WorkspacePage.model_validate_json(path.read_text(encoding="utf8"))
        if not (suite.OUT / (label + ".trace")).exists():
            payload = suite.request(task, suite.TASKS[task])
            payload.plan.steps += hint
            probe = suite.tb.ProbeRetry(workspace=before, issue="order" if task == "timeline" else "script")
            await suite.run(label, payload.model_copy(update=dict(probe=probe, repair_round=1)))
        result = suite.OUT / (label + ".json")
        if result.exists():
            after = WorkspacePage.model_validate_json(result.read_text(encoding="utf8"))
            for key in ("entry_html", "styles_css", "capabilities", "required_capabilities", "data_fields"):
                assert getattr(before, key) == getattr(after, key), key
    if not (suite.OUT / "graph.json").exists() and not (suite.OUT / "guided_graph.trace").exists():
        payload = suite.request("graph", suite.TASKS["graph"])
        payload.plan.steps += "纯本地 DOM，不调用平台或模型。点击显示固定的课堂示例，三个清单数组都为空。"
        await suite.run("guided_graph", payload)


if __name__ == "__main__":
    asyncio.run(main())
