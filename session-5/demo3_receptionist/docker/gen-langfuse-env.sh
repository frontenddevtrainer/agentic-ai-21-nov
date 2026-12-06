#!/usr/bin/env bash
# Generates fresh secrets for the local Langfuse stack. Safe to re-run: existing files are never overwritten.
#   demo3_receptionist/langfuse.env         server-side secrets (databases, signing keys, first admin login)
#   demo3_receptionist/langfuse-client.env  just the project API keys the app/api use to send traces
# Both are git-ignored.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f langfuse.env ] && { echo "langfuse.env already exists - leaving it alone"; exit 0; }

r() { openssl rand -hex "$1"; }
PG=$(r 16); CH=$(r 16); RD=$(r 16); MN=$(r 16)
PK="pk-lf-$(r 16)"; SK="sk-lf-$(r 16)"

umask 077
cat > langfuse.env <<ENV
# --- infrastructure
POSTGRES_USER=postgres
POSTGRES_PASSWORD=$PG
POSTGRES_DB=postgres
DATABASE_URL=postgresql://postgres:$PG@langfuse-postgres:5432/postgres
CLICKHOUSE_USER=clickhouse
CLICKHOUSE_PASSWORD=$CH
REDIS_AUTH=$RD
MINIO_ROOT_USER=minio
MINIO_ROOT_PASSWORD=$MN
LANGFUSE_S3_EVENT_UPLOAD_ACCESS_KEY_ID=minio
LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=$MN
LANGFUSE_S3_MEDIA_UPLOAD_ACCESS_KEY_ID=minio
LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY=$MN
LANGFUSE_S3_BATCH_EXPORT_ACCESS_KEY_ID=minio
LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY=$MN
# --- langfuse
NEXTAUTH_SECRET=$(r 32)
SALT=$(r 32)
ENCRYPTION_KEY=$(r 32)
# --- first-run bootstrap: creates this org, project, API keys and admin login automatically
LANGFUSE_INIT_ORG_ID=helio
LANGFUSE_INIT_ORG_NAME=Helio
LANGFUSE_INIT_PROJECT_ID=front-desk
LANGFUSE_INIT_PROJECT_NAME=Front desk
LANGFUSE_INIT_PROJECT_PUBLIC_KEY=$PK
LANGFUSE_INIT_PROJECT_SECRET_KEY=$SK
LANGFUSE_INIT_USER_EMAIL=admin@helio.local
LANGFUSE_INIT_USER_NAME=Admin
LANGFUSE_INIT_USER_PASSWORD=$(r 12)
ENV

cat > langfuse-client.env <<ENV
LANGFUSE_PUBLIC_KEY=$PK
LANGFUSE_SECRET_KEY=$SK
ENV
echo "Wrote langfuse.env and langfuse-client.env. Admin login: admin@helio.local / see LANGFUSE_INIT_USER_PASSWORD in langfuse.env"
