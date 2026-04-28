# UAV Remote-Sensing Change Detection System

面向无人机遥感巡检场景的变化检测 Web 系统。项目围绕双时相影像变化识别、批量任务编排、云端数据接入、检测结果可视化与巡检报告生成构建，适合作为遥感智能解译、工程化后端服务与前端交互系统的综合展示。

> 公开仓库不包含真实服务器凭据、云存储密钥、模型权重、业务数据、上传文件或生成报告。运行前请根据 `backend/.env.example` 创建本地 `backend/.env`。

## Highlights

- **多模型变化检测**：支持建筑、圈圩、道桥等巡检对象，前端可选择检测模型并提交双时相影像。
- **单图与批量流程**：既支持单对影像快速检测，也支持本地文件夹或 OSS 云端目录批量检测。
- **远程推理编排**：后端可通过 SSH/SCP 调度远程深度学习环境，上传输入、执行推理、下载结果并清理临时文件。
- **云端数据浏览**：集成 OSS 路径浏览、航线/日期目录选择与批量任务触发。
- **报告与动态跟踪**：检测完成后可生成 Word 报告，并从报告中解析变化点，维护动态跟踪记录。
- **完整 Web 交互**：包含登录鉴权、任务进度、结果下载、动态记录表格、Excel 导出和直播监测入口。


## Product Preview

| Login Portal | Single-Pair Detection |
| --- | --- |
| ![Login portal](docs/assets/login.png) | ![Single-pair change detection](docs/assets/变化检测处理.png) |

| Cloud Batch Workflow | Inspection Tracking Records |
| --- | --- |
| ![Cloud batch change detection](docs/assets/批量变化检测.png) | ![Inspection tracking records](docs/assets/动态跟踪记录.png) |

## Tech Stack

| Layer | Stack |
| --- | --- |
| Frontend | HTML5, CSS3, JavaScript, Vue 3 CDN, Font Awesome, SheetJS, flv.js |
| Backend | FastAPI, Uvicorn, Pydantic Settings, SQLAlchemy |
| Auth | JWT, bcrypt/passlib |
| Remote Inference | Paramiko, SCP, configurable SSH execution |
| Cloud Storage | Aliyun OSS SDK |
| Image/Report Utilities | Pillow, python-multipart, generated DOCX report workflow |

## Repository Layout

```text
change-detection-system/
├── backend/
│   ├── app/                    # FastAPI application, configuration, model/SSH services
│   ├── database/               # SQLAlchemy models, schemas and auth services
│   ├── scripts/                # Admin account helper scripts
│   ├── requirements.txt        # Python dependencies
│   └── .env.example            # Safe configuration template
├── frontend/
│   ├── index.html              # Main web console
│   ├── batch-detection.html    # Batch detection workflow
│   ├── login.html              # Login page
│   ├── app.js / auth.js        # Frontend interaction and auth logic
│   └── assets/                 # Static visual assets
├── docs/
│   ├── ARCHITECTURE.md         # System architecture and workflow
│   ├── API_REFERENCE.md        # Core API overview
│   ├── CONFIGURATION.md        # Environment configuration guide
│   └── SECURITY.md             # Public-release hygiene notes
└── README.md
```

## Quick Start

### 1. Create Environment

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate  # Windows
pip install -r requirements.txt
```

### 2. Configure Runtime

```bash
copy .env.example .env
```

Edit `backend/.env` and fill in the required values. For a public or demo deployment, keep credentials in environment variables only; do not commit `.env`.

### 3. Create Admin User

```bash
cd backend
python scripts/create_admin.py
```

You can also provide `ADMIN_USERNAME`, `ADMIN_EMAIL`, and `ADMIN_PASSWORD` through environment variables for non-interactive setup.

### 4. Run Backend and Frontend

```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000/login.html` in a browser.

## Core Workflow

```mermaid
flowchart LR
    A[User uploads T1/T2 images] --> B[FastAPI validates files]
    B --> C{Inference mode}
    C -->|SSH| D[Upload to remote GPU server]
    D --> E[Run model script]
    E --> F[Download mask/result]
    C -->|Cloud API| G[Call external model endpoint]
    C -->|Local placeholder| H[Return demo response]
    F --> I[Frontend visualization]
    G --> I
    H --> I
    I --> J[Batch result package / report / tracking records]
```

## What This Project Demonstrates

- 将遥感变化检测模型封装为可交互 Web 系统，而不是只停留在离线脚本。
- 处理了真实工程里的任务编排问题：文件上传、远程执行、云端目录选择、结果下载、报告生成、记录沉淀。
- 通过配置模板隔离环境差异，使模型路径、SSH 服务器、OSS 配置、JWT 密钥都能在部署时注入。
- 前后端边界清晰，便于后续替换模型、扩展任务类型或接入新的云存储。

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [API Reference](docs/API_REFERENCE.md)
- [Configuration](docs/CONFIGURATION.md)
- [Security Notes](docs/SECURITY.md)

## Public Release Notes

This repository is prepared as a clean showcase version. The following assets are intentionally excluded from Git:

- local virtual environments and caches;
- real `.env` credentials;
- uploaded UAV images and generated task outputs;
- model checkpoints, result archives and Word/PDF/PPT reports;
- local-only notes and legacy prototype files.

## License

No license is specified yet. If this project will be released as an open-source project rather than a private academic showcase, add an explicit license before making it public.
