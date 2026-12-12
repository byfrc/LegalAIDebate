# 法学 AI 辩体（LegalAIDebate）

LegalAIDebate 是一款本地优先的法学辩论训练应用。你可以围绕同一个辩题研究争议、准备立论、练习质询或模拟对辩，也可以创建自己的辩体，让它使用专属资料和工作台。

Apple Silicon Mac 和 Windows 11 x64 的桌面版本均为 **v1.2**。新建对话时，计小白在工作台中央挥手，气泡保留手写的「Hi」。发出第一条消息后，插图收起。

## 安装与升级

| 平台 | v1.2 安装包 | 安装或升级 |
| --- | --- | --- |
| macOS · Apple Silicon | [下载 DMG（314 MiB）](https://github.com/byfrc/LegalAIDebate/releases/download/v1.2/LegalAIDebate-v1.2-arm64.dmg) | 退出旧版，打开 DMG，将 App 拖入原来的「应用程序」目录并选择「替换」。原版若在用户的「应用程序」目录，仍使用该目录。 |
| Windows 11 · x64 | [下载 EXE（1.82 GiB）](https://github.com/byfrc/LegalAIDebate/releases/download/v1.2/LegalAIDebate-v1.2-windows-x64-setup.exe) | 完整安装包已集成工作台启动修复。新用户直接运行 EXE；升级用户先退出旧版，再用原 Windows 账号运行。 |

下载后可在 [v1.2 发布页](https://github.com/byfrc/LegalAIDebate/releases/tag/v1.2) 核对 SHA-256。Mac 版使用 ad hoc 签名，尚未通过 Apple 公证。两端都内置 Python、FastAPI 后端和官方 Ollama 0.40.17 安装资源。Mac 宿主声明支持 macOS 13 起，随包 Ollama 要求 macOS 14 起。Windows 使用 WebView2，缺少此组件时需要联网安装。

### 首次启动与选择模型

1. 打开 App，在首次设置窗口为管理员 `admin` 设置密码。升级用户使用原账号。
2. App 检测本机 Ollama 和模型，优先复用已有服务及已保存的可用模型。需要安装 Ollama 时，使用随包资源。模型权重按需联网下载，下载前可选择保存目录，并查看预计大小和可用空间。
3. 设置向导支持以下四个预设，也会列出其他已安装、支持本地文字生成的模型。macOS 在模型验证环节检查文字回复；Windows 先检查文字生成能力，在首次发送消息时加载模型。
4. Windows 检测期间可点「先进入工作台」，之后从应用菜单继续设置。更换应用使用的模型或模型目录时，macOS 打开「LegalAIDebate → 选择本机模型…」，Windows 打开「应用 → 选择本机模型…」。先保存工作，现有管理流程会重启随包后端并要求重新登录。

| 可下载模型 | Ollama 标签 | 预计下载量 |
| --- | --- | ---: |
| Gemma 4 12B | `gemma4:12b` | 8.0 GB |
| Qwen3.6 27B | `qwen3.6:27b` | 17.8 GB |
| Qwen3.5 9B | `qwen3.5:9b` | 6.6 GB |
| 小米 MiMo-V2.6 9B | `mimo-v2.6:9b` | 6.6 GB |

已有模型分层可减少实际下载量。构建步骤、最低 Ollama 版本及以往设备验收见[桌面安装与构建说明](app/desktop/README.md)。

## 使用工作台

| 入口 | 用法 |
| --- | --- |
| 新建对话 | 输入辩题，可以附加 JPEG、PNG 或 WebP 图片，也支持拖入和粘贴。Enter 发送，Shift + Enter 换行。带图理解取决于模型的视觉能力。 |
| 输入框下方的模式名称 | 在「辩题研究」「备赛方案」「辩论质询」「模拟对手」间切换。 |
| 输入框下方的模型名称 | 显示后端当前配置的模型。点击打开「模型与对话设置」，可以调整检索和回答参数。更换模型使用上面的桌面菜单。 |
| 最近会话 | 按日期浏览或搜索标题，继续、重命名、导出或删除会话。可收起侧栏，扩大对话区。 |
| 我的辩体 | 用自然语言制作或修改 Agent，试用页面后保存草稿或发布。已创建的会话保留对应的已发布配置快照。 |
| 知识库 | 公共法学资料由管理员上传和建立索引；自制 Agent 可使用专属资料。支持 TXT、MD、CSV、PDF、PPT、PPTX，扫描 PDF 的 OCR 取决于可选依赖。 |

专属工作台在沙箱中运行，可通过已声明的操作生成文字、检索资料、保存或读取草稿、删除记录和导出文本。模型回复支持 Markdown 和数学公式，回答可评分并标记为人工审核的训练候选。训练时请核对法律资料的法域、来源和时效；平台未接入实时法律数据库。

## 开发计划

以下功能处于规划阶段，当前发布版本为 v1.2。

### 在对话中切换模型

**会话模型选择器已列入开发计划。** 计划在 macOS 和 Windows 的输入框下方复用现有模型名称作为入口。点击后列出本机已安装的可用模型，勾选当前项。列表底部的「下载或管理模型…」将衔接已有的安装和目录选择流程。

例如，可以先用 Gemma 梳理正方论点，再在同一会话选择 Qwen 练习反方质询。下一条消息使用 Qwen，已有对话继续作为上下文；每条回复旁标出当次实际使用的模型。日常切换无需重启服务或重新登录，生成期间暂时锁定选择器。

会话记住自己的选择，重开时恢复。只有显式选择「设为新会话默认模型」，之后新建的会话才使用新的默认值。跨会话隔离、旧数据兼容和两端的验收用例见[开发交接](HANDOFF.md#会话模型选择器)。

### 把自制 Agent 分享为 Skill

计划在「我的辩体」加入「导出 Skill」。例如，你可以把自己做的“追问教练”打包给同学，只勾选愿意分享的练习材料。同学将在自己的电脑上预览指令、资料和所需能力，确认后用本机模型开始练习。也计划支持导入其他人编写的标准 `SKILL.md` 指令包。第一步通过文件离线交换，后续再提供分享链接。[Skill 导出与导入计划](HANDOFF.md#skill-导出与导入)

### 在同一账号使用多个科目

计划增加科目切换入口。每个科目有自己的练习模式、会话、Agent 和公共知识库。建议用 Java 编程做第二科试点，例如切到 Java 后可以用课程材料练习集合题，切回法学后继续原来的质询。试点科目和上线时间待定。[多科目迁移计划](HANDOFF.md#多科目迁移)

## 数据与备份

| 运行方式 | 默认业务数据位置 |
| --- | --- |
| macOS 桌面版 | `~/Library/Application Support/LegalAIDebate/` |
| Windows 桌面版 | `%LOCALAPPDATA%\LegalAIDebate\`，程序安装在 `%LOCALAPPDATA%\Programs\LegalAIDebate\` |
| 源码版 | `app/backend/data/`，实际以环境配置为准 |

SQLite 保存账号、会话、消息、反馈、Agent 版本和图片元数据。图片原件、公共及专属资料另存为文件，模型权重位于 Ollama 使用的目录。桌面协议首次迁移旧库时会生成 `backups/before-desktop-window-*`；这项备份由迁移条件触发。常规备份可使用以下命令，从仓库根目录执行并替换目标路径。

```bash
app/backend/.venv/bin/python app/backend/sqlite_backup.py bundle-backup \
  app/backend/data/learning_agent.db /path/to/backup.zip \
  --image-dir app/backend/data/images
app/backend/.venv/bin/python app/backend/sqlite_backup.py bundle-restore \
  /path/to/backup.zip /path/to/restored.db \
  --image-dir /path/to/restored-images
```

恢复时指定新的数据库路径及图片目录。完整迁移桌面资料还需要单独保存 `settings.json`、`subjects/` 和 `agent_knowledge/`。设置包含账号密钥，备份按私有数据保管。

## 从源码开发

以下命令适用于 macOS 本地开发。从仓库根目录执行，先启动 Ollama，准备 Python 3.11 和所需的模型。

```bash
ollama pull gemma4:12b
python3.11 -m venv app/backend/.venv
app/backend/.venv/bin/python -m pip install -r app/backend/requirements.txt
bash app/deploy/start_local.sh
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。启动脚本检查 Ollama 和选定模型，默认监听回环地址，并在开发环境生成本机密钥。源码版首次空库默认开发账号为 `admin` / `admin123`，已有数据库沿用原密码。共享或生产部署请配置强密码和随机 `AUTH_SECRET_KEY`。生产部署、HTTPS、vLLM 和 LoRA 服务见[部署说明](app/README_DEPLOY_CN.md)。

本机脚本使用 Ollama。可在启动前指定端口和已安装模型，例如：

```bash
LOCAL_API_PORT=8768 LOCAL_OLLAMA_MODEL=gemma4:e2b bash app/deploy/start_local.sh
```

### 代码入口

| 路径 | 职责 |
| --- | --- |
| `app/frontend/` | 正式工作台、会话和编辑器。蓝白样式和计小白在 `workspace/`，独立设计样稿在 `preview/`。 |
| `app/backend/app/` | FastAPI 路由、账号和 SQLite、Ollama / vLLM 适配、RAG、图片和 Agent 版本管理。 |
| `app/desktop/` | AppKit / WKWebView 宿主、桌面后端、模型向导及 DMG 构建；`windows/` 包含 WinForms / WebView2 宿主和 NSIS 安装器。 |
| `app/deploy/`、`app/training/` | 源码启动与服务器部署、LoRA 训练和评测。 |
| `app/backend/tests/`、`app/desktop/tests/` | 后端接口、数据兼容、桌面生命周期与模型设置回归。 |

### 验证

```bash
(cd app/backend && .venv/bin/python -m unittest discover -s tests -q)
app/backend/.venv/bin/python -m unittest discover -s app/desktop/tests -q
node --check app/frontend/app.js
node --check app/frontend/workspace_markdown_runtime.js
```

v1.2 通过 122 项后端测试和 18 项桌面测试。两个安装包的正式工作台均已验证计小白的显示与收起，并完成真实 Gemma 对话。Windows 覆盖升级在 Wine 中验证，全新 Windows 设备首装仍待实测。Mac 镜像使用 ad hoc 签名，Developer ID 签名与公证仍待完成。发布记录见[开发交接](HANDOFF.md)。

本项目基于 [gemma4-learning-agent](https://github.com/byfrc/gemma4-learning-agent) 开发。前端依赖及图标的许可文件随源码保留。
