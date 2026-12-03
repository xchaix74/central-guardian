#!/usr/bin/env bash
# Generic dev.sh - build + install + verify any service via DC central.
# Usage: ./scripts/dev.sh install | status | selftest
# CG: 1 pool, 1 guardian. Pool is 1 flat folder. DB is light index only.
# GENERIC RULE: dev.sh knows NOTHING about CG version.
# Version lives ONLY in Dockerfile ARG CG_VERSION. dev.sh never reads it,
# never defaults it, never tags the image with it, never passes it as build-arg.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_NAME="${SERVICE_NAME:-central-guardian}"
IMAGE_NAME="${IMAGE_NAME:-central-guardian}"
CONTAINER_NAME="${CONTAINER_NAME:-central-guardian}"
SERVICE_PORT="${SERVICE_PORT:-8440}"
CG_URL="${CG_URL:-http://127.0.0.1:8440}"
CG_HEALTH_URL="${CG_URL}/api/health"
CG_CONFIG_URL="${CG_URL}/api/config"
BUILD_WHEELS_DIR="${ROOT}/.cg-build-wheels"
trap 'cleanup_wheels' EXIT
DC_CENTRAL="${DC_CENTRAL:-${ROOT}/../docker-compose.yml}"
OLD_IMAGE_ID=""
log() { echo "[dev.sh] $*"; }
warn() { echo "[dev.sh][WARN] $*" >&2; }
die() { echo "[dev.sh][ERROR] $*" >&2; exit 1; }
detect_dockerfile() {
  if [ ! -f "${ROOT}/Dockerfile" ]; then die "Dockerfile not found at ${ROOT}/Dockerfile"; fi
  log "Dockerfile OK: ${ROOT}/Dockerfile"
}
detect_service() {
  log "Service: ${SERVICE_NAME} image=${IMAGE_NAME} container=${CONTAINER_NAME} port=${SERVICE_PORT}"
}
detect_health() {
  log "Health endpoint: ${CG_HEALTH_URL}"
}
CG_AVAILABLE=0
CG_STATUS="FAIL"
detect_cg() {
  log "Detect CG: asking ${CG_HEALTH_URL} ..."
  if curl -sf --max-time 5 "${CG_HEALTH_URL}" >/dev/null 2>&1; then
    CG_AVAILABLE=1
    CG_STATUS="OK"
    log "CG status OK - CG is active, alive, usable. Using CG."
  else
    CG_AVAILABLE=0
    CG_STATUS="FAIL"
    warn "CG status FAIL / not up yet - bypass, fly internet first (bootstrap)."
  fi
  log "CG_AVAILABLE=${CG_AVAILABLE} CG_STATUS=${CG_STATUS}"
}
fetch_cg_config() {
  if [ "${CG_AVAILABLE}" = "1" ]; then
    log "Fetch CG config: ${CG_CONFIG_URL}"
    if curl -sf --max-time 5 "${CG_CONFIG_URL}" -o /tmp/cg-config.json 2>/dev/null; then
      log "CG config OK: /tmp/cg-config.json"
      head -c 500 /tmp/cg-config.json; echo ""
    else
      warn "CG config read failed, continuing with defaults. CG is still OK for wheels."
    fi
  else
    log "Bypass: CG not up, skipping fetch_cg_config."
  fi
}
check_blocked() {
  if docker ps --format "{{.Names}} {{.Ports}}" 2>/dev/null | grep -q "${SERVICE_PORT}"; then
    warn "Port ${SERVICE_PORT} already in use. Check docker ps."
  fi
}
resolve_pool_dir() {
  if [ -n "${CG_POOL_DIR:-}" ] && [ -d "${CG_POOL_DIR}" ]; then
    echo "${CG_POOL_DIR}"
    return 0
  fi
  POOL_CAND="${ROOT}/../cg-cache/pool"
  echo "${POOL_CAND}"
  if [ -d "${POOL_CAND}" ]; then
    return 0
  fi
  return 1
}
cleanup_wheels() {
  mkdir -p "${BUILD_WHEELS_DIR}"
  rm -f "${BUILD_WHEELS_DIR}"/*.whl "${BUILD_WHEELS_DIR}"/*.pieces "${BUILD_WHEELS_DIR}"/.keep 2>/dev/null || true
  touch "${BUILD_WHEELS_DIR}/.gitkeep"
  log "Cleanup: wheels removed, .gitkeep kept, folder kept."
}
cleanup_pycache() {
  log "Cleanup pycache: deleting __pycache__ / *.pyc / *.pyo under ${ROOT}"
  find "${ROOT}" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true
  find "${ROOT}" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete 2>/dev/null || true
  log "Cleanup pycache: done."
}
collect_specs() {
  log "Collect specs: CG_AVAILABLE=${CG_AVAILABLE}"
  cleanup_pycache
  mkdir -p "${BUILD_WHEELS_DIR}"
  rm -f "${BUILD_WHEELS_DIR}"/*.whl "${BUILD_WHEELS_DIR}"/*.pieces "${BUILD_WHEELS_DIR}"/.keep 2>/dev/null || true
  if [ "${CG_AVAILABLE}" = "1" ]; then
    log "CG path: copying pyyaml wheel from CG pool -> ${BUILD_WHEELS_DIR}/"
    POOL_DIR="$(resolve_pool_dir || true)"
    log "Pool dir: ${POOL_DIR}"
    if [ -d "${POOL_DIR}" ]; then
      WHEEL_SRC="$(ls -t "${POOL_DIR}"/pyyaml-*cp312*.whl* 2>/dev/null | grep -v "\.pieces$" | head -1)"
      if [ -z "${WHEEL_SRC}" ]; then WHEEL_SRC="$(ls -t "${POOL_DIR}"/PyYAML-*cp312*.whl* 2>/dev/null | grep -v "\.pieces$" | head -1)"; fi
      if [ -z "${WHEEL_SRC}" ]; then WHEEL_SRC="$(ls -t "${POOL_DIR}"/*pyyaml*.whl* "${POOL_DIR}"/*PyYAML*.whl* 2>/dev/null | grep -v "\.pieces$" | head -1)"; fi
      if [ -n "${WHEEL_SRC}" ]; then
        log "Wheel src: ${WHEEL_SRC}"
        WHEEL_BASE="$(basename "${WHEEL_SRC}")"
        WHEEL_DST="$(echo "${WHEEL_BASE}" | sed -E 's/\.whl.*$/.whl/')"
        cp "${WHEEL_SRC}" "${BUILD_WHEELS_DIR}/${WHEEL_DST}"
        log "Wheel dst: ${BUILD_WHEELS_DIR}/${WHEEL_DST}"
      else
        warn "pyyaml wheel not found in pool."
      fi
    else
      warn "Pool dir not found: ${POOL_DIR}."
    fi
    ls -l "${BUILD_WHEELS_DIR}/" || true
    if [ -z "$(ls -A "${BUILD_WHEELS_DIR}/" 2>/dev/null)" ]; then
      warn "Wheel dir empty - DOWNGRADE CG_AVAILABLE=1 -> 0. This trip becomes bootstrap."
      CG_AVAILABLE=0
      CG_STATUS="DOWNGRADED-BOOTSTRAP"
      log "CG_AVAILABLE=${CG_AVAILABLE} CG_STATUS=${CG_STATUS}"
      touch "${BUILD_WHEELS_DIR}/.gitkeep"
    fi
  else
    log "Bypass path: no wheel sent. Dockerfile will install from internet."
    touch "${BUILD_WHEELS_DIR}/.gitkeep"
  fi
}
cg_fetch_and_wait() {
  if [ "${CG_AVAILABLE}" = "1" ]; then
    log "cg_fetch_and_wait: wheel dir ready, continuing to build."
  fi
}
capture_old_image() {
  OLD_IMAGE_ID="$(docker images --format "{{.ID}} {{.Repository}}:{{.Tag}}" 2>/dev/null | grep -F "${IMAGE_NAME}" | head -1 | cut -d " " -f 1 || true)"
  if [ -n "${OLD_IMAGE_ID}" ]; then
    log "Old image captured: ${IMAGE_NAME} ID=${OLD_IMAGE_ID}"
  else
    log "Old image: none for ${IMAGE_NAME}, first build."
  fi
}
do_build() {
  log "Build: docker buildx build --build-arg CG_AVAILABLE=${CG_AVAILABLE} -t ${IMAGE_NAME} ${ROOT}"
  log "Generic rule: CG_VERSION is NOT passed. Dockerfile decides its own CG_VERSION."
  (cd "${ROOT}" && docker buildx build --build-arg CG_AVAILABLE="${CG_AVAILABLE}" -t "${IMAGE_NAME}" .)
  log "Build OK: ${IMAGE_NAME}"
}
do_prune() {
  log "Prune: stopping old container ${CONTAINER_NAME} if present."
  docker stop "${CONTAINER_NAME}" 2>/dev/null || true
  docker rm "${CONTAINER_NAME}" 2>/dev/null || true
  NEW_IMAGE_ID="$(docker images --format "{{.ID}} {{.Repository}}:{{.Tag}}" 2>/dev/null | grep -F "${IMAGE_NAME}" | head -1 | cut -d " " -f 1 || true)"
  if [ -n "${OLD_IMAGE_ID}" ] && [ -n "${NEW_IMAGE_ID}" ] && [ "${OLD_IMAGE_ID}" != "${NEW_IMAGE_ID}" ]; then
    log "Prune: removing old image ID=${OLD_IMAGE_ID} (new ID=${NEW_IMAGE_ID})"
    docker rmi "${OLD_IMAGE_ID}" 2>/dev/null || true
  else
    log "Prune: old image ID same as new or none, skipping explicit rmi."
  fi
  log "Prune: removing dangling images."
  docker image prune -f 2>/dev/null || true
  log "Prune: removing build cache."
  docker builder prune -f 2>/dev/null || true
  log "Prune: done."
}
do_port_mapping() {
  log "Port mapping: ${SERVICE_PORT} -> ${CONTAINER_NAME} (DC central ${DC_CENTRAL})"
  log "dev.sh does NOT edit DC central. Edit DC central yourself. Snippet:"
  echo "  central-guardian:"
  echo "    image: ${IMAGE_NAME}"
  echo "    container_name: ${CONTAINER_NAME}"
  echo "    ports: [\"${SERVICE_PORT}:8440\"]"
  echo "    volumes: [\"./cg-cache/pool:/pool:rw\", \"./central-guardian/db:/app/db\"]"
  log "Run: (cd ${ROOT}/.. && docker compose up -d central-guardian)"
}
do_start() {
  if [ -f "${DC_CENTRAL}" ] && grep -q "^  central-guardian:" "${DC_CENTRAL}"; then
    log "Start via DC central: docker compose up -d central-guardian"
    if (cd "${ROOT}/.." && docker compose up -d central-guardian); then
      log "Start OK via DC central."
      return 0
    fi
    warn "DC central start failed, fallback to docker run. CG must not stay down."
  else
    log "DC central has no central-guardian service, starting via docker run."
  fi
  log "Start via docker run fallback: port ${SERVICE_PORT} on 0.0.0.0 for LAN."
  docker run -d --name "${CONTAINER_NAME}" --restart unless-stopped --network ai-network -p ${SERVICE_PORT}:8440 -e PORT=8440 -e HOST=0.0.0.0 -e PYTHONUNBUFFERED=1 -v "${ROOT}/../cg-cache/pool:/pool:rw" -v "${ROOT}/db:/app/db" "${IMAGE_NAME}"
}
do_selftest() {
  log "Selftest: waiting for CG to answer ${CG_HEALTH_URL} ..."
  for i in 1 2 3 4 5 6 7 8 9 10; do
    if curl -sf --max-time 3 "${CG_HEALTH_URL}" >/dev/null 2>&1; then
      log "Selftest OK: CG answered on attempt ${i}."
      return 0
    fi
    sleep 2
  done
  warn "Selftest FAIL: CG did not answer after 20s."
  return 1
}
do_status() {
  log "Status:"
  docker ps --filter "name=${CONTAINER_NAME}" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' || true
  curl -s --max-time 5 "${CG_HEALTH_URL}" | head -c 500; echo ""
  curl -s --max-time 5 "${CG_URL}/api/stats" | head -c 500; echo ""
}
cmd="${1:-install}"
case "${cmd}" in
  install)
    detect_dockerfile
    detect_service
    detect_health
    detect_cg
    fetch_cg_config
    check_blocked
    collect_specs
    cg_fetch_and_wait
    capture_old_image
    do_build
    cleanup_wheels
    do_prune
    do_port_mapping
    do_start
    do_selftest || true
    do_status
    ;;
  status)
    do_status
    ;;
  selftest)
    do_selftest
    ;;
  *)
    echo "Usage: $0 install | status | selftest"
    exit 1
    ;;
esac
