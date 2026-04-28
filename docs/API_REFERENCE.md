# API Reference

The backend is a FastAPI application. After starting the service, interactive OpenAPI docs are available at `/docs`.

## Health

`GET /api/health`

Returns service status and server timestamp.

## Authentication

`POST /api/auth/register`

Creates a user account.

`POST /api/auth/login`

Authenticates a user and returns a bearer token.

`GET /api/auth/me`

Returns the current authenticated user.

## Single Pair Detection

`POST /api/detect-changes`

Multipart form request:

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `image1` | file | yes | Earlier time-phase image |
| `image2` | file | yes | Later time-phase image |
| `model` | string | no | `building`, `polder`, or `road_bridge` |

Response contains the detection image or remote task metadata, depending on model mode.

## Cloud Folder Browsing

`GET /api/aliyun-connect`

Checks whether OSS configuration is valid.

`GET /api/aliyun-routes`

Lists first-level route folders under the configured `ALIYUN_ROOT_PREFIX`.

`GET /api/aliyun-folders?route=<name>`

Lists date folders for the selected route.

## Batch Detection

`POST /api/upload-folders`

Accepts local folder uploads and prepares a batch detection task.

`POST /api/batch-detect-oss-preview`

Previews OSS batch task metadata before execution.

`POST /api/batch-detect-oss`

Executes a cloud-path batch detection task through the configured remote runtime.

`POST /api/batch-report`

Generates a Word report from batch detection outputs and returns a downloadable URL.

## Tracking Records

`GET /api/inspection-records`

Returns parsed tracking records.

`POST /api/inspection-records`

Persists tracking records to the runtime data store.

## Live Monitor

`GET /api/live/resolve?url=<stream-url>`

Resolves a configured stream URL to a local fallback when `SPECIAL_LIVE_STREAM_URL` is configured.
