FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend .
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
WORKDIR /srv/backend
# Compile Python while building. Otherwise a small server recompiles everything each time it wakes.
ENV PATH="/srv/backend/.venv/bin:$PATH" PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --python-preference only-system
COPY backend .
RUN python -m compileall -q app migrations
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --system twiggy
USER twiggy
CMD ["./start.sh"]
