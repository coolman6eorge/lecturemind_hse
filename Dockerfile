ARG PROFILE=base

FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS web
WORKDIR /frontend
COPY web/package*.json ./
RUN npm ci --no-fund --no-audit
COPY web .
RUN npm run build

FROM python:3.12-alpine3.23@sha256:9a7b46da82fe49a9118e0aa7e35ac3b831aa53ad4f4ebf3e16654732bc958a62 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src LM_STORAGE=/data
WORKDIR /app
RUN apk update && apk upgrade && apk add ffmpeg tzdata libstdc++ && rm -rf /var/cache/apk/* \
    && addgroup -g 10001 lecturemind && adduser -D -u 10001 -G lecturemind lecturemind \
    && mkdir /data && chown 10001:10001 /data && chmod 0700 /data
COPY requirements.txt .

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS ai
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src LM_STORAGE=/data PATH="/opt/venv/bin:$PATH"
WORKDIR /app
RUN apt-get -o Acquire::Retries=4 update && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=4 upgrade -y \
    && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=4 install -y --no-install-recommends ffmpeg tzdata ca-certificates python3.12-venv \
    && rm -rf /var/lib/apt/lists/* && python3.12 -m venv /opt/venv \
    && groupadd -g 10001 lecturemind && useradd --uid 10001 --gid 10001 --create-home lecturemind \
    && install -d -o 10001 -g 10001 -m 0700 /data
COPY requirements-ai.txt requirements.txt

FROM ${PROFILE} AS packages
ARG PROFILE
RUN --mount=type=cache,id=lm-pip-${PROFILE},target=/root/.cache/pip,sharing=locked \
    set -eu; for attempt in 1 2 3; do \
      if python -m pip install --retries 4 --timeout 90 --disable-pip-version-check --no-deps -r requirements.txt; then break; fi; \
      test "$attempt" -lt 3 || exit 1; sleep "$attempt"; \
    done; python -m pip check
ENV TMPDIR=/data
FROM packages AS app
COPY --from=web /frontend/dist web/dist
COPY migrations migrations
COPY alembic.ini .
COPY src src
COPY examples/ru examples/ru
ARG VERSION=local
LABEL org.opencontainers.image.revision=$VERSION
ENV LM_VERSION=$VERSION
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "lecturemind.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
