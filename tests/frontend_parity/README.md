# 桌面工作台迁移验证

所有命令都从仓库根目录执行。测试使用 Python 3.11 的 app/backend/.venv 和 Flutter 3.50.3。保留 dist 里的旧版样例，生成内容放在 Git 忽略的 dist/m12。不要同时运行两个写相同报告的验证程序。禁止用正式账号、真实密钥或未知分享包替换测试数据。

## 快速检查

- `tests/frontend_parity/m0.sh` 核对摘要并跑 M0。依赖 Playwright、Chrome、7zz 和已安装的 v1.5.1。
- `LAD_AUTO=1 app/client/tool/macos.sh` 构建验证宿主并回放两个旧 ZIP。只用模拟模型。
- `LAD_PORTABLE=1 LAD_AUTO=1 app/client/tool/macos.sh` 使用可在 CI 重新生成的练习。不会读取原 ZIP。
- `LAD_PORTABLE=1 app/backend/.venv/bin/python tests/frontend_parity/lab.py dist/m1/flutter/bin/cache/dart-sdk/bin/dart app/client/tool/check.dart` 验证桌面登录、过期响应、重复提交、取消及流式请求。
- 在 Windows 用 PowerShell 运行 `$env:LAD_PORTABLE='1'` 和 `./app/client/tool/windows.ps1 -AutoRun`。去掉环境变量时需要两份摘要匹配的本地分享包。Windows Server 测试不能代替 Windows 11 交互验收。

## M1.2 本机模型

要求 Ollama 已经在 127.0.0.1:11434 运行且装有 gemma4:12b。没有外部 API 回退。先用真实模型生成工作台和局部修复候选，再用固定预览响应比较渲染器。测试使用手工定义的方案，模型只负责编写和修复文件。样例脚本只能在原有 iframe 隔离限制下运行。

```bash
set -euo pipefail
py=app/backend/.venv/bin/python
suite=tests/frontend_parity
mkdir -p dist/m12
for check in local_model repairs constrained manifest_experiment; do
  "$py" "$suite/$check.py" | tee "dist/m12/$check.log"
done
LAD_AUTO=1 LAD_AUDIT=1 app/client/tool/macos.sh
node "$suite/compare.cjs" --compare
"$py" "$suite/recheck.py"
LAD_AUTO=1 LAD_AUDIT=1 "$py" "$suite/lab.py" "$PWD/dist/m12/Audit.app/Contents/MacOS/Lab"
node "$suite/compare.cjs" --compare
LAD_AUTO=1 LAD_LOCAL=1 "$py" "$suite/lab.py" "$PWD/dist/m12/Audit.app/Contents/MacOS/Lab"
```

每个任务将静态验证结果写入 .trace，通过时额外写入 .json。重跑会跳过已有轨迹。需要全新推理时先将 dist/m12/model 整个目录移至独立备份路径。温度为 0.2，重新生成的控件 ID 和行为可能变化。audit.js 的专用检查基于本轮页面，必须核对后才能解释新结果。脚本不会调用用户正在使用的生产后端。

- `audit-X-Y` 的 X 是应用原有检查器返回的结果，Y 是本轮为样例编写的额外交互检查。ok 只表示执行到的断言通过。比较命令要求新旧结果一致，包含预期失败项。
- `before_*` 用于验证确实能发现已知缺陷。修复脚本注入控制、空白输入、窄屏、失败重试四类已知诊断。其余三类由后端发现。单独的 runtime_civil 使用实际探测到的 result 诊断。
- `explicit_*` 为单独补充控件、行为及调用约束的实验。`manifest_*` 仅临时更改提示中的输出示例，不修改模型返回值、权限或生产代码。`guided_*` 为带人工提示的局部修复。
- `LAD_LOCAL` 仅允许摘要匹配的固定样例在自动模式中发起本机模型请求，普通流式聊天仍然是固定响应。审核结果不涉及法律内容准确性。

## 生命周期与中断

```bash
mkdir -p dist/m12
LAD_PORTABLE=1 LAD_RECOVER=1 app/client/tool/macos.sh > dist/m12/recover.log 2>&1
LAD_AUTO=1 LAD_STRESS=1 app/client/tool/macos.sh
```

恢复控制器只终止自己的临时客户端子进程，后端保持运行。测试检查已提交的记录，未保存的 DOM 表单状态不在范围内。压力测试约 30 分钟，首个周期立即执行，此后每 18 秒刷新一次。另开终端，用 `app/backend/.venv/bin/python tests/frontend_parity/sample_host.py PID` 记录压力测试的 Lab 宿主进程。仅采集这个进程，CPU 和内存不含 WebContent、GPU、模型或后端，host.csv 不允许覆盖现有文件。压力测试、采样、双端对照完成后运行 `app/backend/.venv/bin/python tests/frontend_parity/summary.py` 汇总为 dist/m12/validation.json。

## M1.3 同题回放

沿用 M1.2 的依赖。在仓库根目录运行。需要 Node 能加载 playwright，Chrome 可用。回放的输出写入 dist/m13。只有复现本次样例故障时才运行带人工指令的 replay_repairs.py。该脚本的诊断和 audit.js 的控件选择器针对本次生成物，新的模型输出需要单独核对。旧报告同名任务会跳过生成。

```bash
set -euo pipefail
py=app/backend/.venv/bin/python
suite=tests/frontend_parity
"$py" "$suite/replay.py"
"$py" "$suite/replay_repairs.py"
LAD_AUTO=1 LAD_AUDIT=1 LAD_REPLAY=1 app/client/tool/macos.sh
LAD_REPLAY=1 node "$suite/compare.cjs" --compare
```

对照成功只保证两个宿主输出的断言结果一致，需逐行检查 preview-chrome.txt 和 preview-macos.txt 中的失败项。Windows 构建使用独立私有仓库里的合成样例，详见 [M1.3 记录](../../docs/handoff/FLUTTER_M13_RESULTS.md)。

已下载的 Windows 工作流制品解压后可离线复核。最后一个参数是同一批可移植样例在 Mac 上运行后保存的日志。

```bash
app/backend/.venv/bin/python tests/frontend_parity/verify_windows.py dist/m13/windows dist/m13/portable-macos.log
```

检查两份 Windows 日志与参考日志一致，6 张截图有可见内容，且至少有 3 种不同画面。仍需查看截图确认具体布局。此命令不会触发 GitHub Actions。

## M2 共用运行时

保留已安装的 v1.5.1、固定安装包和旧样例。M0 使用发布标签比对两端旧资源，另在 Chrome 回放当前源码。契约测试在同一个 Chrome 中分别加载安装版与工作区。若 Playwright 位于本机 dist/m13/tools/node_modules，先把该目录的绝对路径加入 NODE_PATH。

```bash
set -euo pipefail
mkdir -p dist/m2
suite=tests/frontend_parity
py=app/backend/.venv/bin/python
node "$suite/runtime_contract.cjs" | tee dist/m2/contracts.log
"$suite/m0.sh" | tee dist/m2/m0-final.log
LAD_PORTABLE=1 "$py" "$suite/lab.py" "$PWD/dist/m1/flutter/bin/cache/dart-sdk/bin/dart" app/client/tool/check.dart
LAD_AUTO=1 app/client/tool/macos.sh
cp dist/m1/macos.log dist/m2/old-zip-mac.log
LAD_PORTABLE=1 LAD_AUTO=1 app/client/tool/macos.sh
cp dist/m1/macos.log dist/m2/portable-macos.log
```

以下回放要求 dist/m12/model 和 dist/m13/model 中已有本轮固定的 23 和 11 份页面，不会重新推理。回放会更新对应目录中的 preview 文本，需留存旧结果时先备份。

```bash
set -euo pipefail
for batch in 0 1; do
  LAD_AUTO=1 LAD_AUDIT=1 LAD_REPLAY="$batch" app/client/tool/macos.sh
  LAD_REPLAY="$batch" node tests/frontend_parity/compare.cjs --compare
  LAD_REPLAY="$batch" node tests/frontend_parity/compare.cjs --candidate --compare
done
app/backend/.venv/bin/python tests/frontend_parity/verify_windows.py dist/m2/windows dist/m2/portable-macos.log
```

最后一条只读取已解压的 Windows 制品和同批 Mac 日志。详见 [M2 结果和已知失败项](../../docs/handoff/FLUTTER_M2_RESULTS.md)。

## M3 桌面客户端

[交付说明](../../docs/handoff/FLUTTER_M3_RESULTS.md)列出界面入口、隔离目录和已知限制。交互入口与 M1/M2 验证宿主分开。Mac 使用项目下的 Flutter SDK、Swift 工具和后端虚拟环境，Windows 使用 PATH 中的 Flutter、Visual Studio C++ 工具和项目后端虚拟环境。源码开发版需要保留项目路径。

以下命令在 Mac 项目根目录执行，模型由本机的合成响应服务代替。真实桌面进程通过标准输入输出与 Dart 通信，测试账号仅存在于临时目录。测试中的窗口会短暂显示。截图仅包含测试客户端自己的 Flutter 区域。m3_lifecycle.py 只终止自行启动的临时测试客户端，并等待对应后端退出。

```bash
set -euo pipefail
export PATH="$PWD/dist/m1/flutter/bin:$PATH"
py=app/backend/.venv/bin/python
mkdir -p dist/m3
(cd app/client && flutter pub get --enforce-lockfile && dart analyze && flutter test --no-pub)
"$py" tests/frontend_parity/m3.py "$PWD/dist/m1/flutter/bin/cache/dart-sdk/bin/dart" app/client/tool/desktop_check.dart
app/client/tool/desktop-macos.sh --build-only
"$py" tests/frontend_parity/m3_lifecycle.py
app/client/tool/desktop-macos.sh --smoke
```

- 使用 `app/client/tool/desktop-macos.sh` 或双击 `app/client/启动新版客户端.command` 会构建并打开独立开发版。实机使用的独立数据目录会持久化，测试数据不会写入该目录。
- Windows 使用 `./app/client/tool/desktop-windows.ps1` 构建并运行，`-BuildOnly` 只构建，`-Smoke` 另编译测试入口并执行合成回放。运行时需有 WebView2。桌面联调脚本的解释器替换为 `app/backend/.venv/Scripts/python.exe`，第一个参数使用 Flutter 自带的 dart.exe。
- 只有本机已安装且运行 Ollama 与 gemma4:12b 时再执行下面的可选命令。它会进行一次短问答和模型就绪检查。检索使用真实目录和临时合成条文，三个服务商只用测试字符串进行本地临时启用和断开，不发远程请求。测试不会选择安装或下载模型。

```bash
LOCAL_OLLAMA_BASE_URL=http://127.0.0.1:11434 LOCAL_OLLAMA_MODEL=gemma4:12b \
  dist/m1/flutter/bin/cache/dart-sdk/bin/dart app/client/tool/local_check.dart
```

### M3 补充检查

在 Mac 项目根目录运行以下命令。升级演练需要本地 Git 对象 `4b0324f`。脚本会将旧版源码解到临时目录，复用当前项目后端虚拟环境，在临时目录创建合成账号、历史和资料。若 PATH 有 soffice 会额外生成并验证旧版 PPT。扩展检查在单独的 Release 入口中运行，模拟拖放回调和登录过期，不操作真实剪贴板，不访问模型服务商。

```bash
bash tests/frontend_parity/m3_upgrade.sh
app/client/tool/desktop-macos.sh --exercise
```

Windows 工作流的制品解压后，运行 `app/backend/.venv/bin/python tests/frontend_parity/verify_m3_windows.py <解压目录> dist/m3`。对比两端桌面服务及界面检查的顺序、数量，并检查 8 张截图尺寸、对比度和主要聊天配色。此命令只做离线验证。

## M4 助教制作与分享

在项目根目录执行。需要 M3 同一套 Flutter SDK、后端虚拟环境和 Mac 工具链。模型由本机临时服务模拟，测试账号、图片、会话和分享包均为合成数据。三个 Release 入口共用 Flutter 构建目录，按顺序运行。

```bash
mkdir -p dist/m4
app/client/tool/desktop-macos.sh --build-only
app/backend/.venv/bin/python tests/frontend_parity/m3_lifecycle.py
app/backend/.venv/bin/python tests/frontend_parity/m3.py "$PWD/dist/m1/flutter/bin/cache/dart-sdk/bin/dart" app/client/tool/studio_check.dart >dist/m4/check-extra.log
app/client/tool/desktop-macos.sh --studio
app/backend/.venv/bin/python tests/frontend_parity/verify_m4_windows.py --mac-preview dist/m4
M4_STUDIO_EXERCISE=1 app/client/tool/desktop-macos.sh --studio
M4_IMPORT_EXERCISE=1 app/client/tool/desktop-macos.sh --studio
M4_FORMS_EXERCISE=1 app/client/tool/desktop-macos.sh --studio
app/backend/.venv/bin/python tests/frontend_parity/verify_m4_windows.py --mac dist/m4
M4_INTEROP=1 bash tests/frontend_parity/m3_upgrade.sh
app/client/tool/desktop-macos.sh --smoke
(cd app/client && ../../dist/m1/flutter/bin/dart analyze && ../../dist/m1/flutter/bin/flutter test --no-pub)
(cd app/backend && .venv/bin/python -m unittest discover -s tests -q)
```

- 标准制作流程输出 `dist/m4/interface.log` 以及 library、plan、source、style 四张图。扩展流程使用 [studio_fixture.py](studio_fixture.py) 注入缺文件、脚本报错、重复错误和延迟试聊，输出 `dist/m4/repairs.log`。运行脚本会重写对应日志。界面测试通过 Flutter 回调操作真实 Release 窗口和嵌入式工作台，不覆盖物理键盘与鼠标。
- Mac 标准流程额外采集独立预览的 `preview-source.png` 和 `preview-style.png`。初始样式下脚本填入必填框，第二种样式下只有该字段仍非空时标题才会显示预期背景。只有测试构建包含 WKWebView 快照方法。设置 `M4_IMPORT_EXERCISE=1` 可回放导入后保存、删除原助教、从制作记录恢复、发布和工作台授权。结果见 `dist/m4/consent.log` 与 `consent.png`。
- `M4_FORMS_EXERCISE=1` 用新版文件和旧字段格式回放 42 项操作，包括四类表单、修改后读回、SDK 示例语法检查、诊断定位、查找和发布拦截。日志为 `dist/m4/forms.log`，另有 workflow、operations、example、diagnostic、search 截图。未点击系统复制或发送外部请求。
- 互通测试需要本地存在 `4b0324f`。仅对临时副本执行旧版导出、新版导入再导出和旧版回读，不要指定生产数据目录。
- Windows 本地可在已配置 M3 环境的项目根目录运行 `./app/client/tool/desktop-windows.ps1 -Studio`。工作流见 [flutter-m4-validation.yml](../../.github/workflows/flutter-m4-validation.yml)。
- 新版 Windows 验证制品解压后运行 `app/backend/.venv/bin/python tests/frontend_parity/verify_m4_windows.py <解压目录> dist/m4`。核对 6 组服务、20 项主流程、42 项编辑器、18 项导入权限及两端各 10 张 Flutter 截图，另核对两端实际预览的标题样式。Windows 工作流会对同一 Release 测试程序用不同临时账号执行三次回放，在上传制品前运行 `--windows dist/m4` 校验。独立的 `-Studio` 命令只运行主流程。Mac 单独的 WKWebView 窗口不在 Flutter 截图中。初次 `52224432353` 只有 5 组服务和 3 张截图，误选标题未执行两次预览，不能作为通过样本。

## M4.5 旧版操作兼容

先按 M4 准备独立测试环境。下面的检查在合成账号下运行，不会操作旧版应用或使用实际密钥。最后一条命令只读取旧版的 index.html 和双栏示例。没有旧版安装包时可省略 `--legacy` 及其目录，只校验回放记录和截图。

```bash
mkdir -p dist/m45
M45_EXERCISE=1 app/client/tool/desktop-macos.sh --studio
app/backend/.venv/bin/python tests/frontend_parity/verify_m45.py dist/m45 --legacy "$HOME/Applications/LegalAIDebate.app/Contents/Resources/frontend"
```

- [入口对照](../../docs/handoff/FLUTTER_M45_CONTROLS.md)覆盖旧版带 ID 的表单和控件。校验器检查有无遗漏、开场问题及示例文本，并比较双栏 JSON。动态菜单、快捷键和系统对话框须另行复核。
- [Release 回放](../../app/client/tool/studio_smoke.dart)检查语言、追问、编号、参考图隔离、直接生成、本地双栏示例、历史页面、只读预览、恢复发布、修改选择、布局与离开确认。测试通过控件回调操作，Mac 额外读取 WKWebView 实际宽度、可见性和页面地址。没有读写系统剪贴板。
- Windows 复用 M4 的 Studio 测试版，按 [手动工作流](../../.github/workflows/flutter-m4-validation.yml)的 M4.5 步骤在独立进程执行。需要同步 `app/frontend/examples/debate-compare.json`、`app/frontend/examples/debate-judge.json`、测试与校验器及最新客户端和后端。运行时使用 `dist/m45`。这项工作流不会由提交自动触发。


制作页简化后，M4.5 的回放还覆盖空白创建与双栏示例修改两种裁判生成路径、模型补丁失败、重新生成候选及取消后保留原稿。若本机已有 Chrome 和 Playwright，可在项目根目录执行以下模拟页面检查。脚本阻断浏览器网络请求，模拟生成、检索、存稿、读取、导出，检查窄屏和三栏坐标。

```bash
NODE_PATH="$PWD/dist/m13/tools/node_modules" CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" node tests/frontend_parity/verify_judge.cjs
```
