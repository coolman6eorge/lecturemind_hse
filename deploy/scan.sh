#!/bin/sh
# Проверяем архив локального образа без подключения к сокету Docker из сканера.
set -eu
image=${1:?Передайте ID или имя образа}
out=${2:-artifacts/security}
scanner=aquasec/trivy:0.68.2@sha256:05d0126976bdedcd0782a0336f77832dbea1c81b9cc5e4b3a5ea5d2ec863aca7
mkdir -p "$out" .local
scratch=$(mktemp -d "$PWD/.local/trivy.XXXXXX")
trap 'rm -f "$scratch/image.tar"; rmdir "$scratch"' EXIT
docker run --rm -v lm-cd-trivy:/root/.cache "$scanner" image --download-db-only --timeout 5m --no-progress
docker run --rm --network none -v lm-cd-trivy:/root/.cache "$scanner" version > "$out/trivy-version.txt"
docker image save --output "$scratch/image.tar" "$image"
docker run --rm --network none -v "$scratch:/scan:ro" -v lm-cd-trivy:/root/.cache "$scanner" image \
  --skip-db-update --offline-scan --scanners vuln --format json --severity HIGH,CRITICAL \
  --exit-code 1 --no-progress --timeout 5m --input /scan/image.tar > "$out/trivy.json"
