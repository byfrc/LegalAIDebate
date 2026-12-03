# 法学AI辩体：本地与服务器部署

这套代码是按你上传的 **local_vertical_ai_demo_1000_plus** 项目重构的服务器版本。

## macOS 本机启动

本机开发可直接使用 Ollama 运行已下载的 Gemma4 模型，无需 NVIDIA GPU 或 vLLM。先确保 Ollama 服务已启动，并下载默认模型 `ollama pull gemma4:12b`（约 8 GB）。以下命令适用于尚未创建虚拟环境的全新检出；已有 `app/backend/.venv` 时直接运行启动脚本：

```bash
python3 -m venv app/backend/.venv
app/backend/.venv/bin/pip install -r app/backend/requirements.txt
app/deploy/start_local.sh
```

浏览器打开 `http://127.0.0.1:8765`。首次启动管理员账号为 `admin`，密码为 `admin123`。本地启动脚本默认绑定回环地址，不对局域网开放；如需指定其他 Ollama 模型，可在启动前设置 `OLLAMA_MODEL` 环境变量；内存不足 16 GB 时可改用 `gemma4:e2b`，但它生成 Agent 工作台时常漏掉要求的功能或未接通按钮。共享或公网部署时必须修改 `AUTH_PASSWORD` 和 `AUTH_SECRET_KEY`，并通过环境变量或 `backend/.env` 持久化配置。默认连续失败 5 次后会暂时锁定登录尝试，生产环境还应在 Nginx 或网关层配置限流。服务通过 `Ctrl+C` 停止。

后端每次调用 Ollama 都会设置上下文窗口 `OLLAMA_NUM_CTX`（默认 16384 token，输入与输出合计）。Ollama 自身默认只有 4096：修改含工作台的 Agent 时，仅输入就约 3900 token，输出会被截断。窗口越大占用内存越多；在 24 GB 内存的 M5 Pro 上实测，`gemma4:12b` 在 16384 时推理进程约占 7.5 GB，加载期间系统空闲内存降到约 19%（`ollama ps` 显示的大小偏小，不可作准）；`gemma4:e2b` 在 16384 时约 7.2 GB，在 4096 时约 1.7 GB。内存紧张时可在启动前设为 8192（上述修改场景输入约 3.9k、输出约 1.8k token），但更大的工作台可能仍会截断。登录后 `/api/health` 的 `context_window` 字段显示当前生效值。Agent 配置生成被截断时，界面会直接提示截断，后端日志会记录诊断编号、token 数和终止原因；如需保留失败原文排查，可设置 `AGENT_BUILD_DEBUG_DIR=data/logs/agent_build`（相对 `app/backend`，该目录已被 git 忽略，内容含用户配置，勿外传）。

后端 schema 通过 SQLite `user_version` 进行事务迁移；首次升级会保留旧会话和消息，并将没有账号归属字段的旧会话交给配置的管理员账号。基础权限回归检查可在仓库根目录运行：

```bash
app/backend/.venv/bin/python -m unittest discover -s app/backend/tests -v
```

原项目的核心能力：

- `app_enhanced.py`：Streamlit 页面、知识库上传、多 Agent、LoRA 启动与训练可视化；
- `enhanced_rag.py`：word TF-IDF + char TF-IDF + MMR；
- `training/lora_train_gemma4.py`：Gemma4-E2B 本地 FP16 LoRA；
- `scripts/gemma4_lora_infer_cli.py`：Windows 子进程推理。

服务器版将它们拆成：

```text
frontend/      浏览器端：ChatGPT 风格多轮对话、模型功能切换、知识库上传
backend/       FastAPI：RAG、对话历史、提示词、模型 API、反馈记录
training/      A100 40GB 训练：Gemma4-12B 4bit QLoRA
deploy/        systemd、Nginx、环境脚本
legacy_reference/  原项目关键文件备份，只做参考
```

## 1. 目标服务器目录

建议统一部署到：

```bash
/opt/gemma4_learning_agent
```

## 2. 上传与解压

本地上传压缩包到 AutoDL 后执行：

```bash
cd /opt
unzip /root/autodl-tmp/local_vertical_ai_demo_server.zip -d /opt
mv /opt/local_vertical_ai_demo_server /opt/gemma4_learning_agent
cd /opt/gemma4_learning_agent
chmod +x deploy/*.sh
```

若 AutoDL 没有 `/opt` 写权限，可改用：

```bash
/root/autodl-tmp/gemma4_learning_agent
```

后续命令中的项目路径一起替换即可。

## 3. 首先检查 GPU

```bash
nvidia-smi
```

确认是 A100 40GB，并确认没有其他训练进程占满显存。

## 4. 准备 Web/RAG 环境

```bash
cd /opt/gemma4_learning_agent
bash deploy/01_setup_web_env.sh /opt/gemma4_learning_agent
cp backend/.env.example backend/.env
nano backend/.env
```

配置登录账号：

```ini
AUTH_USERNAME=admin
AUTH_PASSWORD=admin123
AUTH_SECRET_KEY=change-this-to-a-random-long-secret
SESSION_TTL_HOURS=12
APP_TIMEZONE=Asia/Shanghai
```

上述示例账号密码仅用于首次本机联调。共享或公网部署必须设置 `APP_ENV=production`、将 `AUTH_PASSWORD` 换成至少 12 位强密码，并为 `AUTH_SECRET_KEY` 配置至少 32 位随机值；否则 API 会拒绝启动。不要将 `.env` 提交到版本库。登录失败限流默认由单个后端进程执行，多 worker 部署还必须在 Nginx/网关设置来源 IP 限流。
浏览器打开平台后使用账号密码登录“法学AI辩体”，当前只开放 `law` 学科。旧 AI/Java 令牌需要重新登录。
登录页也提供新用户注册入口；注册账号和会话数据会保存到后端 SQLite 数据库。
配置的初始账号为管理员；注册账号默认为学生。知识库上传接口仅允许管理员访问，
学生端只能查看已有资料和使用检索问答。

后端依赖现在支持 TXT、MD、CSV、PDF、PPT、PPTX。旧版 `.ppt` 需要额外安装
LibreOffice：

```bash
apt-get update
apt-get install -y libreoffice
```

法学辩论版已关闭 Java 在线IDE，不需要 JDK。

扫描型 PDF 的 OCR 为可选能力。安装与你的 Web 环境匹配的 PaddlePaddle 和 PaddleOCR
后，可在 `.env` 中保持：

```ini
DOCUMENT_OCR_ENABLED=auto
DOCUMENT_OCR_LANG=ch
DOCUMENT_OCR_DEVICE=cpu
OFFICE_CONVERTER=soffice
```

`auto` 会优先使用 PDF 原生文字；只有页面没有文字时才尝试 PaddleOCR。未安装
PaddleOCR 时，普通文字型 PDF 仍可正常解析；扫描型 PDF 会提示需要安装 OCR。

第一次为了验证前后端通信，可以把：

```ini
MODEL_PROVIDER=mock
```

然后启动开发 API：

```bash
bash deploy/04_start_dev.sh /opt/gemma4_learning_agent
```

另开一个终端测试：

```bash
curl http://127.0.0.1:8000/api/healthz
```

`/api/health` 需要登录令牌；未登录时先用 `/api/healthz` 检查进程可达。此时前端可直接用一个静态服务器测试：

```bash
cd /opt/gemma4_learning_agent/frontend
python -m http.server 8080
```

浏览器访问：

```text
http://服务器IP:8080
```

分离静态页和 API 的开发联调需单独配置同源反向代理或临时开放受控 API 端口及 CORS；正式部署按第 8 步通过 Nginx 同源访问，API 保持回环监听。

## 5. 导入你原项目的数据与模型 Adapter

从你的原项目复制以下内容到服务器项目中：

```text
原项目
├── data/lora_data/*.jsonl                  （历史训练资料，需人工核查）
├── private_data/knowledge_base/*           （先核验法域、来源、版本）
├── runtime_data/feedback.jsonl             （可选，须确认授权）
└── trained_models/gemma4_e2b_lora/adapter  （服务器 12B 不能复用）
```

复制后目标路径：

```text
服务器项目
├── data/lora_data/                          # 审核后才用于训练
├── backend/data/subjects/law/knowledge/     # 核验后的法学资料库
└── backend/data/subjects/law/feedback.jsonl
```

逐份核验并经授权后，再通过管理员上传接口导入需要的资料。

> 重要：`gemma4_e2b_lora/adapter` 不能加载到 Gemma4-12B。LoRA Adapter 与基座模型尺寸、层数、权重形状绑定。你需要在 12B 基座上重新训练新 Adapter。

## 6. 准备 vLLM 环境与下载 12B 模型

```bash
bash deploy/02_setup_vllm_env.sh
bash deploy/03_download_gemma4_12b.sh /opt/gemma4_learning_agent
```

下载完成后确认：

```bash
ls -lh models/gemma/gemma-4-12B-it | head
```

## 7. 先启动 Gemma4-12B 基座推理

```bash
bash deploy/05_start_vllm_with_lora.sh /opt/gemma4_learning_agent
```

若未训练 12B Adapter，它会自动只启动基座模型。

测试：

```bash
curl http://127.0.0.1:8001/v1/models
```

编辑 `backend/.env`：

```ini
MODEL_PROVIDER=openai_compatible
VLLM_BASE_URL=http://127.0.0.1:8001/v1
VLLM_API_KEY=EMPTY
VLLM_MODEL=gemma4-base
```

重启 API 后就会使用 Gemma4-12B 基座模型。

## 8. 正式部署 Nginx + systemd

```bash
apt update
apt install -y nginx

bash deploy/install_systemd.sh /opt/gemma4_learning_agent
systemctl start gemma4-vllm
systemctl start gemma4-learning-api
systemctl status gemma4-learning-api --no-pager
```

先使用 6006/8000 以外的独立 vLLM 端口 8001。Nginx 示例监听 80；公网访问还需配置域名、TLS 证书、HTTPS 和访问控制后再开放。

日志：

```bash
journalctl -u gemma4-learning-api -f
journalctl -u gemma4-vllm -f
```

## 9. A100 40GB 上训练 Gemma4-12B QLoRA

训练不要从网页触发。通过受控命令行运行：

```bash
source /root/miniconda3/etc/profile.d/conda.sh
conda activate gemma4_vllm

cd /opt/gemma4_learning_agent

python training/lora_train_gemma4_qlora.py \
  --model_path models/gemma/gemma-4-12B-it \
  --dataset data/lora_data/student_agent_lora_seed_50.jsonl \
  --output_dir trained_models/gemma4_12b_lora_test \
  --epochs 1 \
  --eval_size 1 \
  --max_length 256 \
  --lr 1e-4 \
  --batch 1 \
  --grad_accum 4 \
  --r 4 \
  --alpha 8 \
  --target attention
```

小样本跑通后，正式训练：

```bash
python training/lora_train_gemma4_qlora.py \
  --model_path models/gemma/gemma-4-12B-it \
  --dataset data/lora_data/student_agent_lora_full.jsonl \
  --output_dir trained_models/gemma4_12b_lora \
  --epochs 2 \
  --eval_size 20 \
  --max_length 512 \
  --lr 1e-4 \
  --batch 1 \
  --grad_accum 8 \
  --r 8 \
  --alpha 16 \
  --target attention
```

## 10. 训练后挂载 Adapter

训练输出：

```text
trained_models/gemma4_12b_lora/adapter
```

`deploy/05_start_vllm_with_lora.sh` 默认查找此路径；若 Adapter 存在其他位置，启动前设置 `LORA_ADAPTER_PATH`。`gemma4-vllm.service` 只启动基座；systemd 挂载 Adapter 需显式修改服务命令并核对 `/v1/models`。

停止当前 vLLM 后，以 LoRA 形式重新启动：

```bash
pkill -f "vllm serve" || true

source /root/miniconda3/etc/profile.d/conda.sh
conda activate gemma4_vllm

vllm serve models/gemma/gemma-4-12B-it \
  --host 127.0.0.1 \
  --port 8001 \
  --served-model-name gemma4-base \
  --dtype bfloat16 \
  --gpu-memory-utilization 0.88 \
  --max-model-len 8192 \
  --enable-lora \
  --lora-modules gemma4-learning=trained_models/gemma4_12b_lora/adapter
```

然后把 `.env` 中的模型名改为：

```ini
VLLM_MODEL=gemma4-learning
```

重启 API：

```bash
systemctl restart gemma4-learning-api
```

## 11. 现场 Demo 顺序

1. 登录法学AI辩体，上传经核验的法条、案例或比赛资料；
2. 在“法学辩题研究”中梳理正反方争议焦点，展开证据查看来源；
3. 用“辩论备赛方案”整理资料研究、立论、质询和复盘任务；
4. 在“法学辩论质询”中练习递进追问；
5. 在“模拟辩论对手”中指定持方，进行多轮文字攻防；
6. 创建个人辩论 Agent，配置角色、风格和专属资料；
7. 为回答评分并保存反馈。

## 12. 当前版本范围

这个部署版**重点完成**：

- 前后端分离；
- Streamlit 多轮问答与提示词迁入 FastAPI；
- 用原项目 `enhanced_rag.py` 的检索思路做后端 RAG；
- A100 40GB 的 Gemma4-12B QLoRA 脚本；
- vLLM + 可选 LoRA + Nginx + systemd 的部署通路（脚本已提供，目标服务器现场状态仍需核验）。

当前上传/解析支持 TXT、MD、CSV、PDF、PPT、PPTX。PDF 会保留页码，PPT/PPTX
会保留幻灯片号；PPTX 还会提取表格和讲者备注。DOCX、XLSX 可在后续阶段接入。

法学资料默认位于 `backend/data/subjects/law/knowledge/`，索引和日志位于同级 law 目录。旧 AI/Java 文件保留但不参与默认检索。升级时将旧 `.env` 中的 `DEFAULT_SUBJECT` 改为 `law`，并将 `KNOWLEDGE_DIR`、`RAG_INDEX_PATH`、`CHAT_LOG_PATH` 和 `FEEDBACK_LOG_PATH` 指向独立 law 目录，参考 `.env.example`。

## 13. AutoDL 一键启动

如果你在 AutoDL 上关机后重启，直接执行：

```bash
bash /root/autodl-tmp/gemma4_learning_agent/app/deploy/06_start_autodl.sh /root/autodl-tmp/gemma4_learning_agent
```

这个脚本会自动完成：

- 清理旧的 `vllm` 和 `uvicorn` 进程；
- 同步前端到 `/var/www/gemma4_learning_agent`；
- 启动 Nginx；
- 启动 vLLM；
- 启动 FastAPI；
- 等待 8000 / 8001 接口就绪。

## 14. 清理旧学科数据

先停止使用目标 SQLite 的旧后端，再运行 `backend/reset_law_workspace.py --apply`（仓库根目录结构则为 `app/backend/reset_law_workspace.py --apply`）。
脚本保留账号、密码、角色及法学数据，备份后删除旧 AI/Java 会话及关联消息、评分、Agent 和配置版本。旧计划、任务表由 v5 迁移删除。
数据库当前自动升级到 v8，迁移和清理分别有备份。不要复制旧数据覆盖新的法学库。

学习计划管理功能已移除。升级后首次启动后端会备份 SQLite，迁移到 v5 删除计划和任务表，再迁移到 v6 建立 Agent 版本表，保留账号、会话、Agent 和回答反馈；辩论备赛方案继续作为对话模式提供。

自制 Agent 使用 SQLite v8 的版本化配置。已有 Agent 自动迁移为已发布 v1；新建时可以保存 v1 草稿或直接发布，编辑可以保存草稿或发布新版本。新会话固定使用创建时的发布配置，旧会话配置不会随 Agent 后续修改改变；专属资料仍按 Agent 共享，尚未冻结资料版本。当前已支持自然语言制作与修改预览、版本差异比较、历史版本回退和文件级工作台 Patch；真实模型与浏览器验收结果以 `DEVELOPMENT_PLAN.md` 和 `HANDOFF.md` 的最新记录为准。

## 15. 阶段五、六隔离验收与生产核对

先在**独立测试目录**配置 `CONVERSATION_DB_PATH`、`KNOWLEDGE_DIR`、`RAG_INDEX_PATH`、`SUBJECT_BASE_DIR`、`AGENT_KNOWLEDGE_DIR`、`CHAT_LOG_PATH`、`FEEDBACK_LOG_PATH`，再启动后端。不要对现有运行数据库使用演练命令。新库会迁移到 schema v8。登录后以管理员通过页面或 `POST /api/knowledge/upload` 导入 `backend/tests/fixtures/law_knowledge/` 中的教学资料，固定检索问题见同目录 `cases.json`。这些资料明确为**自编教学测试内容**，不能当法条或裁判案例。正式资料入库前，管理员须逐份核验官方原文、链接、法域、版本和生效日期，并在知识库同目录维护 `catalog.json`：

```json
{
  "example.md": {
    "jurisdiction": "中华人民共和国",
    "source": "已核验的发布机构与原始链接",
    "effective_date": "YYYY-MM-DD 或明确写不适用"
  }
}
```

元数据修改在下次检索时生效；资料正文变更后应通过上传接口重建索引；同名上传会替换已有资料，操作前请自行保留原始副本。TXT/MD/PDF/PPTX 的解析与位置已纳入测试。扫描 PDF 需要可用的 PaddleOCR；没有提取到文字时上传会给出错误，不应把空文件当作有效资料。检索片段仅是词汇相似的候选，回答应区分资料原文、模型推断和待核实结论；无直接依据的回答需人工抽查，尤其不能凭相似度断言法条适用。

回答由会话所有者评分并勾选训练样本后，可导出到一个**不存在的新文件**供人工审核：

```bash
app/backend/.venv/bin/python app/backend/build_lora_dataset_v1.py --db /absolute/test/learning_agent.db --output /absolute/private/review.jsonl --min-rating 4
```

导出只包含对应用户问题、回答和最少追溯元数据，不包含账号和评分备注；仍可能含用户输入中的个人信息。审核者需逐条核查授权、隐私、法律准确性和模型生成痕迹，删除或修订不合格样本后，才可交给训练流程。导出、训练、LoRA 挂载是三个独立步骤；导出成功不代表推理服务使用了 Adapter。

SQLite 在线一致性备份及隔离恢复命令如下；备份目录应仅对运维账号开放，恢复目标必须尚不存在：

```bash
app/backend/.venv/bin/python app/backend/sqlite_backup.py backup /absolute/test/learning_agent.db /absolute/private/snapshot.sqlite3
app/backend/.venv/bin/python app/backend/sqlite_backup.py check /absolute/private/snapshot.sqlite3
app/backend/.venv/bin/python app/backend/sqlite_backup.py restore /absolute/private/snapshot.sqlite3 /absolute/test/restored.sqlite3
```

公网部署前设置 `APP_ENV=production`、强管理员密码、随机 `AUTH_SECRET_KEY`、精确的 `CORS_ORIGINS`、合理的 `MAX_UPLOAD_MB`，并确认 `MODEL_PROVIDER` 不是 `mock`。API 和 vLLM 应只在回环地址监听，由配置 HTTPS 和访问控制的网关提供外部入口；Nginx 示例的登录与注册 IP 限流是多进程场景的基础保护。部署后执行 `nginx -t`，检查 `/api/healthz`、登录后的 `/api/health` 与 vLLM `/v1/models`：`VLLM_MODEL` 必须等于实际列出的基座 `gemma4-base` 或已挂载的 `gemma4-learning`。再核查 vLLM 启动日志的 Adapter 加载信息，并用真实模型跑阶段三的创建、Patch、发布和新旧会话闭环。本机此次只完成隔离数据库演练；未在目标服务器执行 Nginx/vLLM/LoRA 现场验收。
## 图片附件数据（2026-11-21）

图片输入的本地文件默认存放在 `app/backend/data/images`，可用 `IMAGE_DIR` 指定独立目录。文件与 SQLite 中的 `image_attachments` 元数据必须一起备份和恢复。含图片的数据库会拒绝旧的单文件备份命令；使用 `app/backend/sqlite_backup.py bundle-backup <数据库路径> <备份.zip> --image-dir <图片目录>`，恢复用 `bundle-restore <备份.zip> <新数据库路径> --image-dir <新图片目录>`。首次上线前请在隔离数据上验证备份恢复与目标模型视觉推理。

