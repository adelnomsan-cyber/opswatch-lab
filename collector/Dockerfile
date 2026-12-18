# syntax=docker/dockerfile:1
FROM python:3.15.3-slim-bookworm AS runtime

RUN groupadd --gid 10001 opswatch \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin opswatch \
 && mkdir -p /data /etc/opswatch \
 && chown -R 10001:10001 /data

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /app/requirements.txt

COPY opswatch /app/opswatch
COPY config/targets.yaml /etc/opswatch/targets.yaml

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPSWATCH_DB_PATH=/data/opswatch.db \
    OPSWATCH_TARGETS_FILE=/etc/opswatch/targets.yaml \
    OPSWATCH_METRICS_PORT=9101

USER 10001:10001
EXPOSE 9101

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:9101/metrics', timeout=2).status == 200 else 1)"]

ENTRYPOINT ["python", "-m", "opswatch"]
