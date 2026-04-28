# Architecture

This project packages UAV remote-sensing change detection into a browser-facing engineering system. The design separates user interaction, task orchestration, model execution, storage access and result management.

## Components

| Component | Responsibility |
| --- | --- |
| `frontend/index.html` | Main console for single-image detection, tracking records and live monitor entry |
| `frontend/batch-detection.html` | Batch detection UI for local folders and cloud object storage paths |
| `backend/app/main.py` | FastAPI routes, upload validation, task orchestration and static frontend serving |
| `backend/app/config.py` | Environment-driven runtime configuration |
| `backend/app/services/model_service.py` | SSH/cloud/local model invocation abstraction |
| `backend/app/services/ssh_service.py` | SSH command execution and SCP file transfer |
| `backend/database/` | User model, auth schema, JWT and password hashing services |

## Runtime Flow

```mermaid
sequenceDiagram
    participant U as User
    participant F as Frontend
    participant B as FastAPI Backend
    participant R as Remote Model Runtime
    participant O as OSS / Object Storage

    U->>F: Select model and upload T1/T2 imagery
    F->>B: POST /api/detect-changes or batch task
    B->>B: Validate inputs and create task workspace
    alt SSH inference
        B->>R: Upload inputs via SCP
        B->>R: Execute configured inference script
        R-->>B: Result masks / packages / reports
    else OSS batch inference
        B->>O: Browse route/date folders
        B->>R: Trigger task runner with OSS paths
        R-->>B: Download result archive or report
    else Cloud API
        B->>R: POST images to model endpoint
        R-->>B: JSON result
    end
    B-->>F: Result URL, image, stats or report URL
    F-->>U: Visualize mask, progress and tracking records
```

## Design Decisions

- **Environment-first configuration**: deployment-specific endpoints, credentials and model paths live in `.env`, not in source code.
- **Remote inference abstraction**: the web system can orchestrate existing deep-learning scripts without forcing them into the web backend process.
- **Task artifact separation**: uploaded images, generated reports and archives are runtime data and are excluded from Git.
- **Progressive model replacement**: the frontend exposes task categories while backend scripts remain configurable, making it easier to swap model implementations.

## Extension Points

- Add a real local model backend under `MODEL_TYPE=local`.
- Replace SSH execution with a queue worker for production-scale batch jobs.
- Store task metadata in a managed database instead of local JSON files.
- Add object-storage signed URLs for safer result delivery.
