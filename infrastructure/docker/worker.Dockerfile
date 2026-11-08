# Q-Studio execution worker. Build from the repository root:
#   docker build -f infrastructure/docker/worker.Dockerfile -t qstudio-worker .
#   docker build -f infrastructure/docker/worker.Dockerfile --build-arg WITH_FRAMEWORKS=1 -t qstudio-worker:sdk .
# The worker process starts as root ONLY so the sandbox can drop each job to the unprivileged
# uid 65534 (see SECURITY.md). The ECS task drops all other Linux capabilities.
FROM python:3.13-slim-bookworm
ARG WITH_FRAMEWORKS=0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 MPLBACKEND=Agg \
    PYTHONPATH=/app/packages/quantum-core:/app/apps/api:/app/apps/worker
WORKDIR /app
COPY apps/api/requirements.txt apps/api/requirements-aws.txt apps/worker/requirements-frameworks.txt /tmp/
RUN pip install -r /tmp/requirements.txt -r /tmp/requirements-aws.txt \
 && if [ "$WITH_FRAMEWORKS" = "1" ]; then pip install -r /tmp/requirements-frameworks.txt; fi
COPY packages/quantum-core packages/quantum-core
COPY packages/design-system packages/design-system
COPY apps/api apps/api
COPY apps/worker apps/worker
COPY brand brand
RUN chmod -R a+rX /app && chmod 1777 /tmp
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD python -c "import os,sys,time; p='/tmp/qstudio-worker.heartbeat'; sys.exit(0 if os.path.exists(p) and time.time()-float(open(p).read())<30 else 1)"
CMD ["python", "-m", "qstudio_worker.main"]
