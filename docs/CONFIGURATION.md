# Configuration

The public repository ships only a safe template: `backend/.env.example`. Real credentials and deployment paths must be stored in `backend/.env`, which is ignored by Git.

## Minimal Local Demo

```env
MODEL_TYPE=local
SECRET_KEY=replace-with-a-long-random-secret
```

This mode starts the web application and authentication flow, but does not run a real model.

## SSH Inference Mode

Use this mode when an existing GPU server already contains the model code, checkpoints and inference scripts.

Required values:

```env
MODEL_TYPE=ssh
SSH_HOST=your-host
SSH_PORT=22
SSH_USERNAME=your-user
SSH_PASSWORD=your-password
SSH_PYTHON_PATH=/path/to/python
SSH_WORK_DIR=/tmp/change_detection
SSH_INFERENCE_SCRIPT=/path/to/single_inference.py
```

Batch workflows may also need folder inference scripts, report scripts and ChangeFormer paths. Keep all paths environment-specific and avoid committing them.

## Cloud API Mode

Use this mode when detection is served by an HTTP model endpoint.

```env
MODEL_TYPE=cloud
CLOUD_MODEL_URL=https://your-model-endpoint.example/detect
CLOUD_MODEL_API_KEY=your-api-key
```

## OSS Batch Mode

Cloud folder browsing and OSS batch detection require:

```env
ALIYUN_ACCESS_KEY_ID=your-access-key-id
ALIYUN_ACCESS_KEY_SECRET=your-access-key-secret
ALIYUN_OSS_ENDPOINT=https://oss-region.aliyuncs.com
ALIYUN_OSS_BUCKET=your-bucket
ALIYUN_ROOT_PREFIX=your/root/prefix/
```

## Admin Account

Create an admin account interactively:

```bash
cd backend
python scripts/create_admin.py
```

Or non-interactively:

```bash
set ADMIN_USERNAME=admin
set ADMIN_EMAIL=admin@example.com
set ADMIN_PASSWORD=replace-with-strong-password
python scripts/create_admin.py
```
