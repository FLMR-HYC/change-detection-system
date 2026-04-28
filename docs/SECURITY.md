# Security Notes

This repository has been prepared for GitHub as a clean showcase version.

## Do Not Commit

- `.env` files with SSH passwords, API keys, OSS credentials or JWT secrets.
- Uploaded UAV images, generated masks, result archives, Word reports or local SQLite databases.
- Model checkpoints or private training/evaluation datasets.
- Internal server IPs, usernames, absolute deployment paths or organization-specific object-storage prefixes.

## Included Instead

- `backend/.env.example` with placeholder values.
- Source code with environment-driven defaults.
- Documentation describing the architecture and deployment requirements without exposing private infrastructure.

## Before Making Public

- Rotate any credentials that may have previously existed in local files.
- Re-scan the repository with a secret scanner.
- Confirm that all demo images are approved for public display.
- Add an explicit license only if you intend to open-source the project.
