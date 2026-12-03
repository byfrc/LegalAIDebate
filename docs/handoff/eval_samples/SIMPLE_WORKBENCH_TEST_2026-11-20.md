# 精简提示词复测

日期：2026-11-20。使用 `legal_debate_workbench_simple_prompt.md` 原文，运行 `AGENT_BUILDER_PIPELINE=staged ./.venv/bin/python run_agent_builder_eval.py simple_workbench --trace-stages`。模型为本机 `gemma4:12b`；只写入 Git 忽略的 `app/backend/data/agent_eval/`，未保存或发布 Agent。

结果：分阶段生成成功，页面包含 `index.html`、`styles.css`、`script.js`，只声明 `generate_text`。生成阶段因缺少预览标记触发一次定向脚本修复，最终通过现有静态校验。

| 检查 | 结果 | 依据 |
| --- | --- | --- |
| 辩题、角色、阶段输入 | 通过 | 页面有辩题 textarea、角色和阶段 select。 |
| 调用已声明的 `generate_text`，传入当前值 | 通过 | 模拟点击发出 `generate_text_001` 请求，`prompt` 和 `context` 都含当前三项值。 |
| 返回文字可编辑 | 通过 | 模拟返回的 `text` 写入结果 textarea；该控件可继续编辑。 |
| 生成等待与防重复提交 | 通过 | 请求未完成时显示等待状态，禁用生成按钮。 |
| 失败保留输入与已有结果，可重试 | 通过 | 模拟失败后输入与用户编辑文字保持原值，按钮重新可用，并出现失败提示。 |
| 预览模拟标记 | **未通过** | 脚本读取 `response.preview`，但 `finally` 立即把“预览模拟”提示恢复为等待文字并隐藏；用户看不到持久标记。平台 iframe 外壳另有“预览模拟结果”固定标识。 |
| 蓝色页眉、浅色背景、桌面两栏、手机单列 | 静态部分通过，浏览器待确认 | CSS 有蓝色页眉、浅色背景、桌面 flex 两栏和 768px 单列断点；未做实际宽度与视觉截图。CSS 中两处包含字面 `\\n`，按钮和等待提示的样式可能被浏览器忽略。 |
| 无额外资料检索 | 通过 | 仅声明 `generate_text`，页面没有检索按钮。 |

结论：精简提示词改善了文件与能力完整性，核心生成和编辑行为在脚本模拟中可用；预览标记仍不满足提示词，视觉与真实会话调用尚待验证。本轮是部分通过，不宜以生成器返回成功作为完整验收。后端分阶段专项测试 14 项通过。
