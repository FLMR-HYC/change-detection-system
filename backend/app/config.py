from typing import List, Optional
from datetime import datetime, timezone
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AnyHttpUrl


class Settings(BaseSettings):
    # CORS
    CORS_ORIGINS: List[str] = ["*"]

    # Model invocation mode: "ssh", "cloud", or "local".
    # The public default is intentionally safe and does not require private infrastructure.
    MODEL_TYPE: str = "local"

    # SSH remote inference settings. Fill these in backend/.env when MODEL_TYPE="ssh".
    SSH_HOST: Optional[str] = None
    SSH_PORT: int = 22
    SSH_USERNAME: Optional[str] = None
    SSH_PASSWORD: Optional[str] = None
    SSH_MODEL_PATH: Optional[str] = None
    SSH_PYTHON_PATH: str = "python3"
    SSH_WORK_DIR: Optional[str] = "/tmp/change_detection"
    SSH_CUDA_VISIBLE: Optional[str] = None

    # Single-image inference
    SSH_INFERENCE_SCRIPT: Optional[str] = None
    SSH_BBOX_PAD: int = 20

    # Batch folder inference
    SSH_FOLDER_INFERENCE_SCRIPT: Optional[str] = None
    SSH_ROAD_BRIDGE_FOLDER_INFERENCE_SCRIPT: Optional[str] = None
    SSH_REPORT_SCRIPT: Optional[str] = None
    SSH_CF_REPORT_SCRIPT: Optional[str] = None

    # Cloud-object batch task runner
    SSH_OSS_BATCH_SCRIPT: Optional[str] = None
    SSH_BATCH_ROOT: str = "/tmp/change_detection/batch"
    SSH_BATCH_INPUT_DIRNAME: str = "input"
    SSH_BATCH_OUTPUT_DIRNAME: str = "output"
    SSH_OSS_RESULT_ROOT: str = "/tmp/change_detection/result_oss"

    # Legacy remote directories used by some workflows
    SSH_UPLOAD_BASE: str = "/tmp/change_detection/data"
    SSH_RESULTS_BASE: str = "/tmp/change_detection/results"

    # ChangeFormer / polder detection settings
    SSH_CHANGEFORMER_ROOT: Optional[str] = None
    SSH_CHANGEFORMER_REAL_TEST_DIR: Optional[str] = None
    SSH_CHANGEFORMER_SINGLE_DIR: Optional[str] = None
    SSH_CHANGEFORMER_BATCH_DIR: Optional[str] = None

    # Cloud model settings, required when MODEL_TYPE="cloud".
    CLOUD_MODEL_URL: Optional[AnyHttpUrl] = None
    CLOUD_MODEL_API_KEY: Optional[str] = None
    REQUEST_TIMEOUT: float = 60.0

    # ChangeFormer inference settings
    CF_PYTHON: str = "python3"
    CF_EVAL_SCRIPT: Optional[str] = None
    CF_INPUT_DIR: Optional[str] = None
    CF_CHECKPOINTS_ROOT: Optional[str] = None
    CF_CHECKPOINT_NAME: str = "best_ckpt.pt"
    CF_NET_G: str = "ChangeFormerV6"
    CF_EMBED_DIM: int = 256
    CF_IMG_SIZE: int = 256
    CF_GPU_IDS: str = "0"
    CF_CUDA_VISIBLE: str = "0"
    CF_PROJECT_NAME: str = "changeformer_project"
    CF_DATA_NAME: str = "real_test"

    # Aliyun OSS settings for cloud folder browsing / batch jobs.
    aliyun_access_key_id: Optional[str] = None
    aliyun_access_key_secret: Optional[str] = None
    aliyun_oss_endpoint: Optional[str] = None
    aliyun_oss_bucket: Optional[str] = None
    aliyun_root_prefix: Optional[str] = None

    # Optional live stream mapping.
    SPECIAL_LIVE_STREAM_URL: Optional[str] = None
    SPECIAL_LIVE_FALLBACK_URL: str = "/static/live/demo.flv"

    # JWT authentication settings.
    SECRET_KEY: str = "change-this-secret-in-env"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120

    model_config = SettingsConfigDict(env_file=(".env", "../.env", "../../.env"), env_file_encoding="utf-8")

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()


settings = Settings()
