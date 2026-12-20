# 法学 AI 辩体（LegalAIDebate）

LegalAIDebate 是一款本地优先的法学学习应用。v1.4.1 支持在同一会话里研读法条、分析案例、练习答题和修改文稿，也可以创建带专属资料和工作台的助教。

**v1.4.1 桌面版** 内置 Ollama 安装资源。下载模型后即可在本地推理，无需配置 API Key。登录后可在「模型与对话设置」中直接下载和切换模型，回复默认使用 Markdown。修改模型存储目录请使用应用菜单中的「选择本机模型…」。

**[个人 API 使用说明](PERSONAL_API.md)** 右上角的「管理 API 密钥」可分别保存 DeepSeek、千问、智谱 GLM 的密钥。在「模型与对话设置」切换模型，重新登录会恢复上次保存的选择。启用 API 模型后，输入及手动附加的图片会发给所选服务商，可能产生费用。

## 安装与升级

| 平台 | v1.4.1 下载 | 安装或升级 |
| --- | --- | --- |
| macOS · Apple Silicon | [下载 DMG](https://github.com/byfrc/LegalAIDebate/releases/download/v1.4.1/LegalAIDebate-v1.4.1-arm64.dmg) | 退出旧版，打开 DMG，将 App 拖入原来的「应用程序」目录并选择「替换」。原版若在用户的「应用程序」目录，仍使用该目录。 |
| Windows 11 · x64 | [下载 EXE](https://github.com/byfrc/LegalAIDebate/releases/download/v1.4.1/LegalAIDebate-v1.4.1-windows-x64-setup.exe) | 新用户直接运行 EXE；升级用户先退出旧版，再用原 Windows 账号运行。 |

两个安装包的 SHA-256 见[校验清单](https://github.com/byfrc/LegalAIDebate/releases/download/v1.4.1/SHA256SUMS-v1.4.1.txt)。Mac 版使用本地签名，未经 Apple 公证。两端都内置 Python、FastAPI 后端和官方 Ollama 0.40.17 安装资源。Mac 宿主声明支持 macOS 13 起，随包 Ollama 要求 macOS 14 起。Windows 使用 WebView2，缺少此组件时需要联网安装。

### 首次启动与选择模型

1. 打开 App，在首次设置窗口为管理员 `admin` 设置密码。升级用户使用原账号。
2. App 检测本机 Ollama 和模型，优先复用已有服务及已保存的可用模型。需要安装 Ollama 时，使用随包资源。模型权重按需联网下载，下载前可选择保存目录，并查看预计大小和可用空间。
3. 设置向导支持以下四个预设，也会列出其他已安装、支持本地文字生成的模型。macOS 在模型验证环节检查文字回复；Windows 先检查文字生成能力，在首次发送消息时加载模型。
4. Windows 检测期间可点「先进入工作台」，登录后可在工作台选择模型。如需更换存储目录，macOS 打开「LegalAIDebate → 选择本机模型…」，Windows 打开「应用 → 选择本机模型…」。使用原生菜单前请保存工作，更换目录会重启随包后端并要求重新登录。

| 可下载模型 | Ollama 标签 | 预计下载量 |
| --- | --- | ---: |
| Gemma 4 12B | `gemma4:12b` | 8.0 GB |
| Qwen3.6 27B | `qwen3.6:27b` | 17.8 GB |
| Qwen3.5 9B | `qwen3.5:9b` | 6.6 GB |
| 小米 MiMo-V2.6 9B | `mimo-v2.6:9b` | 6.6 GB |

已有模型分层可减少实际下载量。构建步骤、最低 Ollama 版本及以往设备验收见[桌面安装与构建说明](app/desktop/README.md)。

## 使用工作台

新会话默认进入法学学习。

| 入口 | 用法 |
| --- | --- |
| 新建对话 | 默认进入「法学学习」。点击任务示例会把可编辑的提示追加到输入框，保留草稿和附件。可以附加 JPEG、PNG 或 WebP 图片，也支持拖入和粘贴。Enter 发送，Shift + Enter 换行。带图理解取决于模型的视觉能力。 |
| 输入框下方的模式名称 | 显示当前会话的学习模式或助教名称。点击「更多任务」可查看八个学习示例。使用自定义助教时，点击「退出当前助教」返回新的法学学习会话。 |
| 输入框下方的模型名称或右上角「模型与对话设置」 | 下载或切换本机模型，调整检索开关、证据数和回答上限。对话默认允许 8,192 个词元，最高 12,288 个。需要 5,000 字以上长文时，将滑块拉到最右并说明目标篇幅。实际字数受模型和剩余上下文影响。 |
| 最近会话 | 按日期浏览或搜索标题，继续、重命名、导出或删除会话。可收起侧栏，扩大对话区。 |
| 我的助教 | 用自然语言制作或修改 Agent，试用页面后保存草稿或发布。已创建的会话保留对应的已发布配置快照。 |
| 知识库 | 公共法学资料由管理员上传和建立索引；自制 Agent 可使用专属资料。支持 TXT、MD、CSV、PDF、PPT、PPTX，扫描 PDF 的 OCR 取决于可选依赖。 |

发送问题后，聊天区会先显示“正在思考”和等待时间。收到正文后，文字逐段显示，下方更新汉字数和用时。点停止按钮可以中断生成，已收到的片段仅保留在当前页面，原问题回到输入框。

写长文时可直接提出“以指导案例 2 号为主题，写一篇 5000 字以上的论文”。平台会引导模型从标题起笔，分节完成正文。词元上限决定最多能生成多少内容，实际篇幅仍会波动。如果模型提示达到长度限制，可以发送“继续”。

专属工作台在沙箱中运行，可通过已声明的操作生成文字、检索资料、保存或读取草稿、删除记录和导出文本。模型回复支持 Markdown 和数学公式，回答可评分并标记为人工审核的训练候选。训练时请核对法律资料的法域、来源和时效，第三方资料的下载时间不能证明法律效力。

法学学习、助教对话和工作台文字生成默认使用 Markdown。较长的回答可按内容使用标题、列表、加粗、表格和引用，短答直接写自然段。需要其他格式时，可以在问题或助教指令中指定，例如“只输出纯文本”或“只返回 JSON 对象”。

### 在工作台下载和切换模型

登录后点击输入框下方的模型名称，或打开右上角的「模型与对话设置」。在「本机模型」中可以看到四个预设和当前 Ollama 目录下其他支持本地文字对话的模型。向下滚动可查看完整列表。云端模型和纯嵌入模型不会列出。

- 点击「下载」将模型保存到当前 Ollama 模型目录。列表显示预计下载量和当前分层进度。每次下载一个模型，关闭设置仍会继续下载，请保持应用运行。可以取消下载或在失败后重试。
- 已下载的模型点击「使用」即可切换，无需重新登录。新请求会使用所选模型，正在生成的回答保持原模型。聊天和自定义助教共用该选择。应用外安装模型后，点击「刷新列表」。
- 模型文件在本机共用。桌面初始管理员的选择同步到启动设置，其他账号和源码版的选择按账号存放在业务数据库旁的 `models/` 目录。更换模型目录仍使用桌面应用菜单。
- 本机桌面版和默认回环地址的源码启动脚本启用此功能。远程 Ollama、共享服务器及 OpenAI 兼容服务沿用服务端配置。

### 中国法律与案例

打开「知识库 → 中国法律与案例」，输入“民法典第577条”“刑法第十七条之一”“指导案例1号”或公报案例全名、案号，点击「查原文」。直接查阅无需启动模型。一次最多匹配两份文件，显示至多五段结果。对话启用 RAG 后也会按名称、条号和部分常见主题自动检索。自定义助教需要开启公共知识库。只有题意而未指定法规时可能漏检，建议补充法律名称和条号。

安装包仅附 [Chinese Law Dataset](https://github.com/lttxzmj/chinese-law-dataset) 的标题和编号目录。正文按需从 jsDelivr 下载，失败时尝试 GitHub Raw。文件服务可以看到请求的公开文档路径和 IP，应用不会向其提交账号、问题、附件或完整对话。默认允许下载，关闭「允许联网获取」后只读取本地缓存。每个账号最多缓存 50 MiB，满后淘汰最早下载的文档。超过 24 小时的文件下次使用时尝试刷新，失败时标注旧缓存。清除下载缓存不删除本地上传或已存入对话的引用。

目录随版本更新，第三方数据可能延迟或存在疏漏。正式引用请核对[国家法律法规数据库](https://flk.npc.gov.cn/)和[最高人民法院](https://www.court.gov.cn/)发布的原文与效力信息。

## 版本兼容性

v1.4.1 沿用 v1.2 的 SQLite v8，新增的在线资料缓存独立存放。曾使用早期 v1.3 测试版的用户请注意，v1.4.1 无法直接打开 SQLite v9。保留原数据及备份，切勿直接降低版本号。

## 离线分享自制助教

收发双方都需要安装支持分享包的版本。导出、预览和导入无需模型、API 密钥或在线账号。已发布的旧安装包没有这两个入口。

1. 在「我的助教」找到助教，点击「分享」。只有草稿时先发布。如果发布后又修改了草稿，本次分享仍使用已发布版本。
2. 核对指令、流程、工作台源码和可执行操作。背景图和专属资料默认不选。资料列表反映当前专属目录，和助教版本分开管理。勾选有权分享的附件，点击「导出分享包」。
3. 将 ZIP 原文件交给接收者。接收者登录后，在「我的助教 → 导入助教」选择文件，核对内容、权限和附件。取消预览不会创建副本或执行工作台。
4. 确认后可直接「开始对话」或「编辑助教」。同一账号在相同学科再次导入同一文件会打开已有副本，保留修改。导入其他版本会创建新副本。删除副本后可以重新导入。

**分享前请检查隐私。** 接收者可以查看、修改和转发指令、页面源码和所选文件。平台不会附带个人密钥、模型设置、会话、聊天附件、工作台记录或公共知识库内容。写进指令、代码或资料的个人信息不会自动清除。

**仅导入可信来源。** 文件校验无法证明作者身份。导入时会解析所选资料，打开工作台时会执行沙箱内的页面代码。导入的工作台请求调用模型、检索资料或下载文本时，主界面会请求确认。对话和工作台沿用接收者的模型及资料外发设置，个人 API 可能产生费用。

每包最多 32 份专属资料，ZIP 及解压后合计各不超过 64 MB，单份资料还受本机上传限制。扫描件和旧版 PPT 取决于本机解析支持。资料无法解析时可以修复后重新分享，或取消勾选。当前仅支持本平台生成的完整包，不支持单独导入第三方 `SKILL.md`。

### 从辩论训练扩展到综合法学学习

v1.4.1 新会话已默认进入“法学学习”。学生可以在同一个工作台查阅法条、理解法学理论、分析案例、梳理程序与证据、准备考试、修改论文和法律文书。比如上传一份脱敏案例后，可以先整理时间线，再对照讲义分析争点，最后写一份案例评析。需要练习攻防时可以直接在对话中提出要求。

旧辩论会话保留原模式，仍可在历史中打开。详见[综合法学学习说明](HANDOFF.md#综合法学学习)。

## 数据与备份

| 运行方式 | 默认业务数据位置 |
| --- | --- |
| macOS 桌面版 | `~/Library/Application Support/LegalAIDebate/` |
| Windows 桌面版 | `%LOCALAPPDATA%\LegalAIDebate\`，程序安装在 `%LOCALAPPDATA%\Programs\LegalAIDebate\` |
| 源码版 | `app/backend/data/`，实际以环境配置为准 |

个人 API 密钥存入 macOS 钥匙串或 Windows 凭据管理器，业务目录备份不含密钥。

SQLite 保存账号、会话、消息、反馈、Agent 版本和图片元数据。图片原件、公共及专属资料另存为文件，模型权重位于 Ollama 使用的目录。桌面协议首次迁移旧库时会生成 `backups/before-desktop-window-*`；这项备份由迁移条件触发。常规备份可使用以下命令，从仓库根目录执行并替换目标路径。

```bash
app/backend/.venv/bin/python app/backend/sqlite_backup.py bundle-backup \
  app/backend/data/learning_agent.db /path/to/backup.zip \
  --image-dir app/backend/data/images
app/backend/.venv/bin/python app/backend/sqlite_backup.py bundle-restore \
  /path/to/backup.zip /path/to/restored.db \
  --image-dir /path/to/restored-images
```

恢复时指定新的数据库路径及图片目录。完整迁移桌面资料还需要单独保存 `settings.json`、`subjects/`、`agent_knowledge/` 和账号模型偏好目录 `models/`。设置包含账号密钥，备份按私有数据保管。

## 从源码开发

以下命令适用于 macOS 本地开发。从仓库根目录执行，先启动 Ollama，准备 Python 3.11 和所需的模型。

```bash
# 可选。也可在登录后从「模型与对话设置」下载
ollama pull gemma4:12b
python3.11 -m venv app/backend/.venv
app/backend/.venv/bin/python -m pip install -r app/backend/requirements.txt
bash app/deploy/start_local.sh
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。启动脚本检查 Ollama 和选定模型，默认监听回环地址，并在开发环境生成本机密钥。源码版首次空库默认开发账号为 `admin` / `admin123`，已有数据库沿用原密码。共享或生产部署请配置强密码和随机 `AUTH_SECRET_KEY`。生产部署、HTTPS、vLLM 和 LoRA 服务见[部署说明](app/README_DEPLOY_CN.md)。

本机脚本使用 Ollama。可在启动前指定端口和默认模型。已保存的账号选择优先于默认模型。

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
node --check app/frontend/agent-share.js
node --check app/frontend/workspace_markdown_runtime.js
```

[v1.4.1 发布说明与校验值](https://github.com/byfrc/LegalAIDebate/releases/tag/v1.4.1)
