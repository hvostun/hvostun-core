#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ "${COMPOSE_FILE:-}" == *override* ]]; then
  echo "COMPOSE_FILE must not include compose.override.yml" >&2
  exit 1
fi
unset COMPOSE_FILE

for arg in "$@"; do
  case "$arg" in
    *override* | *--profile*)
      echo "refusing deploy argument: ${arg}" >&2
      exit 1
      ;;
  esac
done

if [[ ! "${BACKEND_IMAGE:-}" =~ ^ghcr\.io/hvostun/hvostun-backend@sha256:[0-9a-f]{64}$ ]]; then
  echo "BACKEND_IMAGE must be ghcr.io/hvostun/hvostun-backend@sha256:<64 hex>" >&2
  exit 1
fi

for f in .env rag.env traefik-dynamic.yml; do
  if [[ ! -f "$f" ]]; then
    echo "missing host file ${ROOT}/${f}" >&2
    exit 1
  fi
done

compose=(docker compose -f compose.deploy.yml)
config="$("${compose[@]}" config)"

if grep -q -- '--api' <<<"$config"; then
  echo "deploy proxy must not enable Traefik --api" >&2
  exit 1
fi

if "${compose[@]}" config --format json | python3 -c '
import json, sys
cfg = json.load(sys.stdin)
volumes = json.dumps(cfg["services"]["proxy"].get("volumes") or [])
sys.exit(1 if "docker.sock" in volumes else 0)
'; then
  :
else
  echo "deploy proxy must not mount docker.sock" >&2
  exit 1
fi

if ! "${compose[@]}" config --format json | python3 -c '
import json, sys
cfg = json.load(sys.stdin)
for name, svc in cfg["services"].items():
    for port in svc.get("ports") or []:
        if port.get("host_ip") != "127.0.0.1":
            sys.exit(name + " publishes a port beyond loopback")
'; then
  echo "deploy must publish ports on 127.0.0.1 only" >&2
  exit 1
fi

if [[ "${1:-}" == "up" ]]; then
  "${compose[@]}" pull prestart backend
  trivy_image="aquasec/trivy:0.70.0@sha256:be1190afcb28352bfddc4ddeb71470835d16462af68d310f9f4bca710961a41e"
  # Same Trivy version and flags as ci.yml, regardless of what the host has installed.
  # Debian has HIGH CVEs without a fixed package; a rebuild cannot remove them.
  # mirror.gcr.io times out from the Selectel host, so ghcr.io goes first.
  # Secret scanning stalls on the small host; ci.yml already scans secrets.
  docker run --rm \
    -v /var/run/docker.sock:/var/run/docker.sock \
    -v hvostun-trivy-cache:/root/.cache/trivy \
    "$trivy_image" image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 \
    --db-repository ghcr.io/aquasecurity/trivy-db:2 \
    --db-repository mirror.gcr.io/aquasec/trivy-db:2 \
    --java-db-repository ghcr.io/aquasecurity/trivy-java-db:1 \
    --java-db-repository mirror.gcr.io/aquasec/trivy-java-db:1 \
    --timeout 15m --no-progress \
    "${BACKEND_IMAGE}"
  "${compose[@]}" up -d db
  ready=0
  for _ in $(seq 1 30); do
    if "${compose[@]}" exec -T db pg_isready -U postgres -d hvostun_production >/dev/null; then
      ready=1
      break
    fi
    sleep 1
  done
  if [[ "${ready}" -ne 1 ]]; then
    echo "db is not ready for pre-migration backup" >&2
    exit 1
  fi
  POSTGRES_DB=hvostun_production BACKUP_CLEAN=0 BACKUP_COMPOSE_FILES=deploy \
    bash scripts/db_backup.sh
fi

"${compose[@]}" "$@"

detach=0
for arg in "$@"; do
  if [[ "${arg}" == "-d" || "${arg}" == "--detach" ]]; then
    detach=1
  fi
done

if [[ "${1:-}" == "up" && "${detach}" -eq 1 ]]; then
  deadline=$((SECONDS + 120))
  healthy=0
  while (( SECONDS < deadline )); do
    if "${compose[@]}" ps --format json | python3 -c '
import json
import sys

raw = sys.stdin.read().strip()
if not raw:
    sys.exit(1)
if raw.startswith("["):
    items = json.loads(raw)
else:
    items = [json.loads(line) for line in raw.splitlines() if line.strip()]
for item in items:
    if item.get("Service") != "backend":
        continue
    health = item.get("Health") or ""
    status = item.get("Status") or ""
    if health == "healthy" or "(healthy)" in status:
        sys.exit(0)
sys.exit(1)
'; then
      healthy=1
      break
    fi
    sleep 2
  done
  if [[ "${healthy}" -ne 1 ]]; then
    echo "backend did not become healthy within 120s" >&2
    "${compose[@]}" logs --no-color backend prestart >&2 || true
    exit 1
  fi
fi
