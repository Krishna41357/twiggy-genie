#!/bin/sh
# Migrate, load the dataset (an upsert, so it is safe on every start), then serve.
set -e
alembic upgrade head
python -m app.seed
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "*"
