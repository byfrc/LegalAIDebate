# LegalAIDebate 独立窗口版

## Flutter 桌面候选版 v1.6.0

macOS arm64 使用 Flutter 3.50.3、Python 3.11 和 Xcode 命令行工具。在项目根目录准备 app/backend/.venv，将 Flutter 放到 dist/m1/flutter 或设置 FLUTTER_ROOT，执行 `bash app/desktop/build_macos.sh`。DMG 位于 dist/macos。安装后从应用包启动 DebateBackend，使用正式数据目录。可通过 GEMMA4_DESKTOP_DATA_DIR 指定隔离测试目录。

Windows x64 先运行 `.github/workflows/flutter-windows-build.yml`，将 flutter-windows-x64 制品解压到 dist/windows-build/flutter-windows-x64，确保 legalai_lab.exe 和 data/app.so 位于其内。准备 dist/windows-build/cache 内的 python-3.11.9-embed-amd64.zip 和 webview-bootstrap.exe，按 windows/python-requirements.lock 每项准备一个 CPython 3.11 Windows x64 兼容 wheel，放入 dist/windows-build/wheels。在已安装 NSIS、osslsigncode 的 Mac 执行 `bash app/desktop/windows/build.sh`，安装程序位于 dist/windows。随包 Ollama 资源在构建时校验。安装程序不包含本地账户、密钥或 Ollama 对话模型权重。

## 旧版记录

Apple Silicon Mac v1.5.1 和 Windows 11 x64 v1.5.1 安装包内置 Python、FastAPI 和 Ollama 0.40.17 安装资源，使用 SQLite v8。升级或回退前请先备份业务目录。

两个版本共用蓝白对话界面。新会话默认进入法学学习，知识库支持按需下载法规与案例。联网选项、缓存清理及资料来源见[法律库使用说明](../../README.md#中国法律与案例)。新会话中央显示挥手说「Hi」的计小白，第一条消息出现后收起。输入框下方显示当前会话类型，侧栏可搜索历史、管理助教和打开知识库。

v1.5.1 支持[登录后直接下载和切换模型](../../README.md#在工作台下载和切换模型)。前端、原生向导共用 `app/backend/app/ollama_local.py` 中的模型目录和下载协议。原生菜单仍负责选择模型目录。

## 安装与升级

1. 退出旧版 LegalAIDebate。0.1.5 关闭网页后可能仍在后台，可在「活动监视器」搜索 LegalAIDebate 并退出。保留现有 Ollama 服务。
2. 打开 `dist/macos/LegalAIDebate-v1.5.1-arm64.dmg`。将 App 拖入应用程序目录，并从该目录打开。镜像内的 Applications 快捷方式指向系统应用程序目录。如果旧版在用户的「应用程序」目录，升级时选择原目录。
3. 新用户在窗口中设置管理员 `admin` 的密码，已有用户使用原账号。App 会检测 Ollama，尝试启动本机已有的服务，并检查模型。上次选择的模型可用时直接复用。首次运行时若已有默认的 `gemma4:12b`，会验证它能返回文字后直接使用。
4. 可在模型选择器指定模型保存位置。下载前显示目标目录、预计大小和可用空间。Ollama v0.40.17 由安装包提供，macOS 在应用数据目录内展开并验证官方签名，Windows 运行内置的官方安装程序。指定目录后，应用通过独立的本机端口访问该目录，退出时关闭自己启动的专用服务。缺少的模型需联网下载。升级保留已保存的账号和模型，切换目录或卸载应用会保留模型文件。
5. 失败时可重试、改选或点「稍后设置」进入登录页，读取已有资料和历史。在「LegalAIDebate → 选择本机模型…」可再次打开选择器。先保存当前工作，更换时会重启随包后端并要求重新登录。

Windows 新用户直接运行 `dist/windows/LegalAIDebate-v1.5.1-windows-x64-setup.exe`。完整包已内置“正在打开工作台…”的启动修复。升级时先退出旧版，再用原 Windows 账号运行同一安装包。从「应用 → 选择本机模型…」更改目录。Windows 使用 WebView2，缺少该组件时需联网安装。Windows 首次设置仅确认模型支持本地文字对话，第一次发送消息时加载模型。检测阶段可点「先进入工作台」，之后从应用菜单恢复设置。0.1.9 会隐藏临时下载地址中的签名参数，短暂断线时最多自动重试两次。下载错误窗口中的「重试」会继续请求同一模型，保留所选目录。

点击输入框下方的模型名称打开「模型与对话设置」。未安装的预设模型可点击「下载」，完成后点击「使用」即可切换。关闭设置后下载仍会继续，请保持应用运行。

### 可下载的模型

| 模型 | Ollama 标签 | 约下载量 | 最低 Ollama 版本 |
| --- | --- | ---: | --- |
| Gemma 4 12B | `gemma4:12b` | 8.0 GB | 0.30.9 |
| Qwen3.6 27B | `qwen3.6:27b` | 17.8 GB | 0.30.0 |
| Qwen3.5 9B | `qwen3.5:9b` | 6.6 GB | 0.30.0 |
| 小米 MiMo-V2.6 9B | `mimo-v2.6:9b` | 6.6 GB | 0.40.15 |

大小按官方模型分层估算，已有相同分层时实际下载量可更小。选择器也会列出本机其他具备文字生成能力的本地模型，并过滤云端和嵌入模型。已有 Ollama 版本过低时，窗口会提示所需版本，可更新后重试或改选。桌面 App 声明支持 macOS 13 起，自动安装的 Ollama 0.40.17 要求 macOS 14 起。[Ollama 官方发行包](https://github.com/ollama/ollama/releases/tag/v0.40.17)

正式数据位于 `~/Library/Application Support/LegalAIDebate/`。首次升级保留原目录，并在其中的 `backups/before-desktop-window-*` 生成私有备份，包含一致性数据库快照、图片、公共及私有知识库目录与原始 `settings.json`。备份含账号密钥，按原数据目录的保密级别保存。已有 Web 版保持原来的部署和账号初始化方式。

桌面故障页可重试并在 Finder 显示 `logs/window.log`。关闭最后一个窗口或按 ⌘Q 即退出。启动协议用私有管道传递随机会话凭据和就绪端口，后端持有数据目录锁并绑定回环地址。窗口使用内存 Cookie 存储，工作台继续使用沙箱 iframe。应用没有向页面注册原生脚本消息处理器。

## 从源码构建

在 Apple Silicon Mac 安装 Xcode Command Line Tools 和 arm64 Python 3.11。Windows 构建另需预先准备交叉构建目录。构建无需服务商密钥。从仓库根目录执行相应脚本。

```sh
bash app/desktop/build_macos.sh
bash app/desktop/windows/build.sh
```

脚本使用 `dist/desktop-build/` 中的独立环境，按锁定版本安装 Python 依赖，用 PyInstaller 冻结后端，用 Swift 编译窗口，最后生成 ad hoc 签名的 DMG 并验证签名和镜像。业务前端通过文件清单复制，包含本地 marked、DOMPurify、KaTeX、字体与许可证。构建不读取旧版 App 或打包机的业务数据库。0.1.5 临时构建目录内发现的 PyInstaller spec 和启动器仅用于确认 bundle ID、旧目录结构与账号格式。

Windows 构建使用 `dist/windows-build/wheels/` 内的离线依赖。请按 `windows/python-requirements.lock` 准备 Windows x64 Python 3.11 的安装包，包括 keyring、pywin32-ctypes 和 quickjs-ng。Mac 和 Windows 均使用 quickjs-ng 的仅编译接口检查脚本，无需另装 Node.js。

隔离验证可通过环境变量 `GEMMA4_DESKTOP_DATA_DIR` 指定数据目录。它只作用于收到该环境变量的进程。Finder 正常打开时沿用正式数据目录。桌面入口回归命令如下。

```sh
app/backend/.venv/bin/python -m unittest discover -s app/desktop/tests -q
```

## 0.1.8 界面更新与本机升级

「最近会话」标题已加大加粗，工作台、对话及登录等页面精简了标题说明。默认窗口内容区上限为 1440 × 900，实际尺寸适配屏幕可用区域。消息区随窗口伸展，正文和按钮沿用原尺寸。

Apple Silicon DMG 已通过镜像和 ad hoc 签名校验。镜像副本在独立数据目录完成真实 Gemma 对话，121 项后端和 10 项桌面测试通过。本机从 0.1.7 原位升级并打开新版登录页，数据库各表、设置、图片和知识库经核对与升级前备份一致。

## 0.1.7 模型设置验收

- 从只读 DMG 复制 App，校验镜像和 App 签名。隔离数据下在原生选择器选中已有的 Gemma 4 12B，随后看到登录页。打包后的聊天 API 使用该模型完成了真实对话，重开后读取到保存的模型。
- 从 GitHub 下载官方 Ollama 0.40.17 压缩包，用同一份文件在隔离目录完成解包、哈希、开发者签名和安装验证，并成功启动该版本的模型服务。在独立的 Ollama 0.34.4 实例中，从空模型列表选择 Gemma，经官方仓库拉取、复用本地缓存的分层并完成真实文字推理。
- 121 项后端测试和 10 项桌面测试通过。桌面测试覆盖缺少 Ollama、已有服务未启动、仅下载所选模型、系统或服务版本过低、失败重试及跳过。
- 四个预设标签已核对官方目录。Qwen3.6、Qwen3.5 和 MiMo 的本机推理、全新 Mac 的首次启动及系统授权提示仍待实测。

## 0.1.6 本机验收（2026-11-22）

| 项目 | 结果 |
| --- | --- |
| 安装镜像 | arm64，约 94 MiB。从只读镜像复制 App 后，`codesign --verify --deep --strict` 和 `hdiutil verify` 通过。App 与后端均随包提供。 |
| 窗口内交互 | 隔离账号登录后看到四个内置模式、自制 Agent、资料和历史。在沙箱工作台输入辩题与双方观点，由真实模型生成分析，显示格式化结果，并成功保存草稿。 |
| 文件与历史 | 通过原生保存面板导出 2,897 字节的 Markdown，再通过原生文件面板将该文件导入知识库，确认索引完成。打开图片会话可见原图与回答，系统输入框可重命名会话。 |
| 图片与模型 | 打包后的 API 接收一张生成的红色图形，`gemma4:12b` 回答「红色」。真实工作台文字生成也已在窗口中验证。 |
| 生命周期 | 关闭窗口后原宿主、后端与监听端口均退出。强制结束宿主后，后端收到管道 EOF 并退出。重复启动保留同一数据目录的原实例。外部 Ollama 和 0.1.5 继续运行。最终镜像两次隔离启动在模型服务不可达时分别用 2.4 秒和 1.2 秒建立监听。 |
| 数据兼容 | 在正式 v8 数据的隔离副本上核对账号、角色、密码哈希以及会话、消息、Agent 版本与附件计数。备份与原图片和资料内容一致。回归还覆盖已有同名学生账号重启后保持其角色。 |
| 本机正式升级 | 从 0.1.5 原位升级到 0.1.6（构建号 6），随包后端启动并显示独立登录窗口。正式数据库各表、图片及知识库内容与升级前备份一致，既有账号配置保留。 |
| 自动化 | 原有 121 项后端回归、新增 1 项桌面生命周期回归以及两份前端 JS 语法检查通过。未携带桌面 Cookie 或使用错误 Origin 的请求返回 403。 |

一次重开测试让中间构建使用了默认目录。已逐字节恢复原始设置，核对数据库全部表及图片、知识库文件与启动前备份一致，并保留了该备份。最终构建在打开正式目录前检查旧版后台进程，该条件已在 0.1.5 运行时复测。

本轮在 macOS 26.6.2 验证。最低系统版本在包中声明为 macOS 13，尚待最低版本及干净设备实测。图片拖放和截图粘贴未逐项手工验收。公开分发仍需 Developer ID 签名和公证。
