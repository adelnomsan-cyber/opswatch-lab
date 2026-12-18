# syntax=docker/dockerfile:1
FROM python:3.15.3-slim-bookworm AS runtime

RUN groupadd --gid 10001 receiver \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin receiver \
 && mkdir -p /data && chown -R 10001:10001 /data

WORKDIR /app
COPY receiver.py /app/receiver.py

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RECEIVER_DATA_DIR=/data
USER 10001:10001
EXPOSE 8085

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8085/health', timeout=2).status == 200 else 1)"]

ENTRYPOINT ["python", "/app/receiver.py"]
