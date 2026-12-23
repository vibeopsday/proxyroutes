# build.sh passes BASE_IMAGE from .env; the default is for "docker compose up" from a clone.
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY app/ VERSION /app/
# An empty /data owned by the user below, so that a named volume starts writable. No RUN: the image builds for any platform.
COPY --chown=1000:1000 docker/data/ /data/
# Container-internal values; anything host-specific is set in the compose file.
ENV PYTHONPATH=/app VERSION_FILE=/app/VERSION DATA_DIR=/data BIND_ADDR=0.0.0.0 PORT=8080
USER 1000:1000
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)"]
CMD ["python", "-m", "proxyroutes"]
