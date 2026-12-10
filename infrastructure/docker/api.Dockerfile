# Q-Studio API image (Starlette/Uvicorn). Build from the repository root:
#   docker build -f infrastructure/docker/api.Dockerfile -t qstudio-api .
FROM python:3.13-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/packages/quantum-core:/app/apps/api:/app/apps/worker \
    MPLBACKEND=Agg QSTUDIO_SERVE_WEB=false
WORKDIR /app
COPY apps/api/requirements.txt apps/api/requirements-aws.txt /tmp/
RUN pip install -r /tmp/requirements.txt -r /tmp/requirements-aws.txt
COPY packages/quantum-core packages/quantum-core
COPY packages/design-system packages/design-system
COPY apps/api apps/api
COPY database database
COPY knowledge knowledge
COPY brand brand

FROM base AS api
RUN groupadd -r qstudio && useradd -r -g qstudio -d /app -s /usr/sbin/nologin qstudio && mkdir -p /app/var && chown qstudio /app/var
USER qstudio
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "qstudio_api.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "2", "--app-dir", "/app/apps/api"]
