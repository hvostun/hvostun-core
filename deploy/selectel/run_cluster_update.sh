#!/usr/bin/env bash
# Run on the Selectel host as root, after SSH.
# Pulls backend/scripts/set_red_flag_quota_cluster.py over SCP and executes
# it inside the production backend container.
#
#   bash run_cluster_update.sh
#   bash run_cluster_update.sh --apply
#
# SCRIPT_SOURCE can be user@host:path or a local file already on the server.
# If it is unset, the script asks for it.
# Default is dry-run. --apply writes cluster and for_expert after a DB dump.

set -euo pipefail

REMOTE_TMP="/tmp/set_red_flag_quota_cluster.py"
CONTAINER_SCRIPT="/app/backend/scripts/set_red_flag_quota_cluster.py"
BACKUP_DIR="${BACKUP_DIR:-/opt/hvostun-core/.data/backup}"
APPLY=0

usage() {
  echo "usage: bash run_cluster_update.sh [--apply]" >&2
  echo "       SCRIPT_SOURCE=user@host:path bash run_cluster_update.sh [--apply]" >&2
  exit 1
}

for arg in "$@"; do
  case "$arg" in
    --apply) APPLY=1 ;;
    -h | --help)
      echo "usage: bash run_cluster_update.sh [--apply]"
      echo "       SCRIPT_SOURCE=user@host:path bash run_cluster_update.sh [--apply]"
      exit 0
      ;;
    *)
      echo "unknown argument: ${arg}" >&2
      usage
      ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root on the server" >&2
  exit 1
fi

if [[ -z "${SCRIPT_SOURCE:-}" ]]; then
  read -r -p "SCP source of set_red_flag_quota_cluster.py: " SCRIPT_SOURCE
fi
if [[ -z "${SCRIPT_SOURCE}" ]]; then
  echo "SCRIPT_SOURCE is empty" >&2
  exit 1
fi

if [[ -f "${SCRIPT_SOURCE}" ]]; then
  cp "${SCRIPT_SOURCE}" "${REMOTE_TMP}"
else
  echo "scp ${SCRIPT_SOURCE} -> ${REMOTE_TMP}"
  scp "${SCRIPT_SOURCE}" "${REMOTE_TMP}"
fi

if [[ ! -s "${REMOTE_TMP}" ]] || ! grep -q "RED_FLAG_QUOTA_CHIPS" "${REMOTE_TMP}"; then
  echo "downloaded file is not set_red_flag_quota_cluster.py" >&2
  exit 1
fi

backend_id="$(
  docker ps -q \
    --filter label=com.docker.compose.project=hvostun-core \
    --filter label=com.docker.compose.service=backend \
    --filter status=running
)"
db_id="$(
  docker ps -q \
    --filter label=com.docker.compose.project=hvostun-core \
    --filter label=com.docker.compose.service=db \
    --filter status=running
)"
if [[ -z "${backend_id}" || -z "${db_id}" ]]; then
  echo "running hvostun-core backend or db container not found" >&2
  exit 1
fi

if [[ "${APPLY}" -eq 1 ]]; then
  mkdir -p "${BACKUP_DIR}"
  stamp="$(date +%Y-%m-%d_%H%M%S)"
  dump="${BACKUP_DIR}/hvostun_production_${stamp}.sql"
  docker exec "${db_id}" pg_dump -U postgres -d hvostun_production --no-owner --no-acl >"${dump}"
  cp "${dump}" "${BACKUP_DIR}/hvostun_production.sql"
  echo "Wrote ${dump}"
fi

docker cp "${REMOTE_TMP}" "${backend_id}:${CONTAINER_SCRIPT}"
if [[ "${APPLY}" -eq 1 ]]; then
  docker exec -i "${backend_id}" python scripts/set_red_flag_quota_cluster.py --apply
else
  docker exec -i "${backend_id}" python scripts/set_red_flag_quota_cluster.py --dry-run
fi
rm -f "${REMOTE_TMP}"
