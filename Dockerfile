FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src LM_STORAGE=/data
WORKDIR /app
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 lecturemind && useradd --uid 10001 --gid 10001 --create-home lecturemind \
    && install -d -o 10001 -g 10001 -m 0700 /data
FROM runtime AS app
ARG REQUIREMENTS=requirements.txt
COPY ${REQUIREMENTS} requirements.txt
RUN python -m pip install --no-cache-dir --no-deps -r requirements.txt && python -m pip check
COPY migrations migrations
COPY alembic.ini .
COPY src src
ARG VERSION=local
LABEL org.opencontainers.image.revision=$VERSION
ENV LM_VERSION=$VERSION
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "lecturemind.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
