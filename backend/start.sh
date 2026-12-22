#!/bin/sh
# Migrate, load the dataset (an upsert, so it is safe on every start), then serve.
set -e
alembic upgrade head
python -m app.seed
# Genie calls this same server's MCP endpoint.
export MCP_URL="${MCP_URL:-http://127.0.0.1:${PORT:-8000}/mcp}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "*"
