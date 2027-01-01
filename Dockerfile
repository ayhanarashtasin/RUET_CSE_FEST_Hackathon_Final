FROM node:24-alpine AS screens
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/backend

# uv is mounted only for this step, so it is not part of the image.
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.13.1,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-cache --compile-bytecode --no-python-downloads

COPY backend/app ./app
COPY data /app/data
COPY --from=screens /frontend/dist /app/frontend/dist

USER nobody
# One process: the workers run inside it. sh is needed for ${PORT}, and exec passes on Render's stop signal.
CMD ["sh", "-c", "exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
