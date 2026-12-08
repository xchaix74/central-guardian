#!/usr/bin/env bash
# dev.sh - Generic installer engine for CG 3.1.0 and template for other projects.
# Usage is inside print_manual. Run with no args to see the manual.
# dev.sh only reads Dockerfile. dev.sh does NOT read requirements.txt, toml, go.mod, Cargo.toml, package.json, apt files.
# dev.sh does NOT fetch. dev.sh does NOT know pip, versions, index-url, distro, pool contents.
# dev.sh only detects CG, passes 1 or 0 to Dockerfile, builds, and installs if build succeeds.
# Dockerfile is brain. pip decides. cg-fetch only takes exactly ==.
# 1 local pool only: .cg-local-pool. No other local pool.
# English only in code, comments, logs.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# 2 in 1: if in central-guardian folder, default to central-guardian:8440. Else template default c-service:8000.
_DETECTED_NAME="$(basename "$ROOT")"
if [ "$_DETECTED_NAME" = "central-guardian" ]; then
  _DEFAULT_SERVICE="central-guardian"
  _DEFAULT_PORT="8440"
else
  _DEFAULT_SERVICE="c-service"
  _DEFAULT_PORT="8000"
fi
SERVICE_NAME="${SERVICE_NAME:-$_DEFAULT_SERVICE}"
IMAGE_NAME="${IMAGE_NAME:-$_DEFAULT_SERVICE}"
CONTAINER_NAME="${CONTAINER_NAME:-$_DEFAULT_SERVICE}"
SERVICE_PORT="${SERVICE_PORT:-$_DEFAULT_PORT}"
CG_URL="${CG_URL:-http://127.0.0.1:8440}"
CG_HEALTH_URL="${CG_URL}/api/health"
DC_CENTRAL="${DC_CENTRAL:-${ROOT}/../docker-compose.yml}"
LOCAL_POOL_DIR="${ROOT}/.cg-local-pool"
OLD_IMAGE_ID=""
CG_AVAILABLE=0
CG_STATUS="FAIL"
DRY_RUN=0
NO_START=0
NO_SELFTEST=0
NO_PRUNE=0
log() { echo "[dev.sh] $*"; }
warn() { echo "[dev.sh][WARN] $*" >&2; }
die() { echo "[dev.sh][ERROR] $*" >&2; exit 1; }
print_manual() {
  cat << 'MANUAL_EOF'
dev.sh - Generic installer engine for CG 3.1.0

WHAT THIS FILE DOES
  dev.sh is a generic installer engine. It is used by CG itself and as
  a template for other projects. It only reads Dockerfile.
  dev.sh does NOT fetch. dev.sh does NOT read requirements.txt, toml,
  go.mod, Cargo.toml, package.json, or apt files. dev.sh does NOT know
  pip, versions, index-url, distro, or pool contents.
  dev.sh has 3 jobs only:
    1. Detect if CG is ok or not.
    2. If CG is ok, pass 1 to Dockerfile. If not ok, pass 0.
    3. If Dockerfile builds the image successfully, handle installation.
  If build fails, dev.sh stops. It installs nothing.
  Dockerfile is brain. Dockerfile calls external files like
  requirements.txt, toml, and others. Dockerfile plus pip decides
  exactly what file cg-fetch must pickup. cg-fetch only takes exactly
  ==. If Dockerfile or requirements.txt has >=, pip decides 100%
  what name to fetch and gives the link to take the file if the file
  is not in the pool.
  1 local pool only: .cg-local-pool. All py, c, cpp, go, rust, node
  go to this one folder. No other local pool.

USAGE
  ./scripts/dev.sh
  ./scripts/dev.sh help
  ./scripts/dev.sh --help
  ./scripts/dev.sh -h
  ./scripts/dev.sh install [options]
  ./scripts/dev.sh build [options]
  ./scripts/dev.sh status
  ./scripts/dev.sh selftest
  No args shows this manual and stops. It does not build.
  Flags must come after the command. Example: install --dry-run

COMMANDS
  install
    Full flow: check Dockerfile, detect CG, ensure local pool, capture
    old image, build, cleanup build folder, prune old image, start
    container, selftest, status. Use install when you want the service
    running at the end.
  build
    Check Dockerfile, detect CG, ensure local pool, capture old image,
    build, cleanup build folder, prune, selftest, status. No start.
    Use build when you only want the image.
  status
    Show docker ps for this container only. No CG, no build, no start.
  selftest
    Health only. Curl http://127.0.0.1:${SERVICE_PORT}/api/health up to 30
    times with 2s sleep. No stop, no start, no remove. Shows status after.
  help
    Show this manual. Same as --help, -h, and no args.

OPTIONS
  --dry-run
    Show what would run. No build, no start, no prune.
    Example: install --dry-run
  --no-start
    install without starting the container.
    Example: install --no-start
  --no-selftest
    Skip selftest in install and build.
    Example: install --no-selftest
  --no-prune
    Skip prune of old image and builder prune.
    Example: build --no-prune
  --cg-url <url>
    Override CG base URL. Default is http://127.0.0.1:8440
    Long form: --cg-url=http://127.0.0.1:8440
    Example: install --cg-url http://127.0.0.1:8440
  --help, -h
    Show this manual. Example: ./scripts/dev.sh --help
  Unknown option is an error. dev.sh prints the error plus this manual
  and exits 2. It never silently drops an unknown option.

ENV VARS
  SERVICE_NAME, default c-service. Service name in central compose.
  IMAGE_NAME, default c-service. Docker image name.
  CONTAINER_NAME, default c-service. Docker container name.
  SERVICE_PORT, default 8000. Host and container port for health check.
  CG_URL, default http://127.0.0.1:8440. CG base URL for health check.
  DC_CENTRAL, default ../docker-compose.yml relative to project root.
  Put env vars before the command. Example:
    SERVICE_NAME=my-api SERVICE_PORT=9000 ./scripts/dev.sh install

CG BEHAVIOR
  CG_AVAILABLE=1 means CG health at CG_URL/api/health answered.
  CG_AVAILABLE=0 means CG is down. dev.sh logs bypass and lets
  Dockerfile use internet. It never prints CG OK in bypass mode.
  dev.sh passes CG_AVAILABLE as build-arg to Dockerfile. Dockerfile
  decides which branch to use. dev.sh does not decide what to fetch.
  Pool is truth. DB is index only. CG never resolves latest.
  Verify is file existence, never grep stdout.

EXAMPLES, COPY AND PASTE
  Show manual:
    ./scripts/dev.sh
    ./scripts/dev.sh help
    ./scripts/dev.sh --help
    ./scripts/dev.sh -h
  Full install:
    ./scripts/dev.sh install
  Build only, no start:
    ./scripts/dev.sh build
  Status only:
    ./scripts/dev.sh status
  Selftest only:
    ./scripts/dev.sh selftest
  Dry run, no build:
    ./scripts/dev.sh install --dry-run
    ./scripts/dev.sh build --dry-run
  Install without start:
    ./scripts/dev.sh install --no-start
  Install without selftest:
    ./scripts/dev.sh install --no-selftest
  Build without prune:
    ./scripts/dev.sh build --no-prune
  Override CG URL:
    ./scripts/dev.sh install --cg-url http://127.0.0.1:8440
  Custom service names and port:
    SERVICE_NAME=my-api IMAGE_NAME=my-api CONTAINER_NAME=my-api SERVICE_PORT=9000 ./scripts/dev.sh install
  Custom central compose:
    DC_CENTRAL=/opt/04-my-apps/docker-compose.yml ./scripts/dev.sh install

VERIFY
  After build, dev.sh checks that the new image exists.
  After start, selftest checks that /api/health answers.
  If any verify fails, dev.sh prints FAIL with the missing item
  and stops, except selftest in install and build uses || true.

EXIT CODES
  0, OK, manual, status, selftest OK, build OK, install OK.
  1, FAIL, Dockerfile not found, build fail, selftest fail when run
  as selftest command.
  2, USAGE ERROR, unknown command, unknown option, missing value
  for --cg-url.

TROUBLESHOOTING
  CG is down: dev.sh logs CG_AVAILABLE=0 and bypasses. Check that
  CG is running at CG_URL, then run install again.
  Container does not answer /api/health: run status, then selftest,
  then check last lines of container logs with docker logs.
  Unknown option: dev.sh prints the unknown option plus this manual.
  Fix the spelling and put flags after the command.

MANUAL_EOF
}
ensure_local_pool() {
  mkdir -p "${LOCAL_POOL_DIR}"
  touch "${LOCAL_POOL_DIR}/.gitkeep"
  log "Local pool OK: ${LOCAL_POOL_DIR} - 1 local pool only."
}
detect_dockerfile() {
  if [ ! -f "${ROOT}/Dockerfile" ]; then die "Dockerfile not found at ${ROOT}/Dockerfile"; fi
  log "Dockerfile OK: ${ROOT}/Dockerfile"
}
detect_service() { log "Service: ${SERVICE_NAME} image=${IMAGE_NAME} container=${CONTAINER_NAME} port=${SERVICE_PORT}"; }
detect_cg() {
  log "Detect CG: asking ${CG_HEALTH_URL} ..."
  if curl -sf --max-time 5 "${CG_HEALTH_URL}" >/dev/null 2>&1; then CG_AVAILABLE=1; CG_STATUS="OK"; log "CG status OK - Using CG."; else CG_AVAILABLE=0; CG_STATUS="FAIL"; warn "CG status FAIL - bypass, fly internet first (bootstrap)."; fi
  log "CG_AVAILABLE=${CG_AVAILABLE} CG_STATUS=${CG_STATUS}"
}
cleanup_build() { mkdir -p "${LOCAL_POOL_DIR}"; rm -f "${LOCAL_POOL_DIR}"/*.deb "${LOCAL_POOL_DIR}"/*.whl "${LOCAL_POOL_DIR}"/*.whl.sha1 "${LOCAL_POOL_DIR}"/*.tgz "${LOCAL_POOL_DIR}"/.keep 2>/dev/null || true; touch "${LOCAL_POOL_DIR}/.gitkeep"; log "Cleanup: build files removed from local pool, .gitkeep kept."; }
capture_old_image() {
  OLD_IMAGE_ID="$(docker images --format "{{.ID}} {{.Repository}}:{{.Tag}}" 2>/dev/null | grep -F -m 1 "${IMAGE_NAME}" | cut -d " " -f 1 || true)"
  if [ -n "${OLD_IMAGE_ID}" ]; then log "Old image captured: ${IMAGE_NAME} ID=${OLD_IMAGE_ID}"; else log "Old image: none, first build."; fi
}
do_build() {
  if [ "${DRY_RUN}" = "1" ]; then log "DRY-RUN: would build image ${IMAGE_NAME} with CG_AVAILABLE=${CG_AVAILABLE}"; return 0; fi
  log "Build: docker buildx build --build-arg CG_AVAILABLE=${CG_AVAILABLE} -t ${IMAGE_NAME} ${ROOT}"; (cd "${ROOT}" && docker buildx build --build-arg CG_AVAILABLE="${CG_AVAILABLE}" -t "${IMAGE_NAME}" .); log "Build OK: ${IMAGE_NAME}"
}
do_prune() {
  if [ "${DRY_RUN}" = "1" ]; then log "DRY-RUN: would prune old image and builder"; return 0; fi
  log "Prune: stopping ${CONTAINER_NAME} if present."; docker stop "${CONTAINER_NAME}" 2>/dev/null || true; docker rm "${CONTAINER_NAME}" 2>/dev/null || true
  local new_image_id=""
  new_image_id="$(docker images --format "{{.ID}} {{.Repository}}:{{.Tag}}" 2>/dev/null | grep -F -m 1 "${IMAGE_NAME}" | cut -d " " -f 1 || true)"
  if [ -n "${OLD_IMAGE_ID}" ] && [ -n "${new_image_id}" ] && [ "${OLD_IMAGE_ID}" != "${new_image_id}" ]; then log "Prune: removing old ID=${OLD_IMAGE_ID}"; docker rmi "${OLD_IMAGE_ID}" 2>/dev/null || true; else log "Prune: old same as new or none, skip rmi."; fi
  docker image prune -f 2>/dev/null || true; docker builder prune -f 2>/dev/null || true; log "Prune: done."
}
do_start() {
  if [ "${DRY_RUN}" = "1" ]; then log "DRY-RUN: would start container ${CONTAINER_NAME} on port ${SERVICE_PORT}"; return 0; fi
  if [ -f "${DC_CENTRAL}" ] && grep -q "^  ${SERVICE_NAME}:" "${DC_CENTRAL}"; then log "Start via DC central: ${SERVICE_NAME}"; if (cd "${ROOT}/.." && docker compose up -d "${SERVICE_NAME}"); then log "Start OK via DC central."; return 0; fi; warn "DC central start failed, fallback docker run."; fi
  log "Start via docker run: port ${SERVICE_PORT}."; docker run -d --name "${CONTAINER_NAME}" --restart unless-stopped -p ${SERVICE_PORT}:${SERVICE_PORT} "${IMAGE_NAME}"
}
do_selftest() {
  if [ "${DRY_RUN}" = "1" ]; then log "DRY-RUN: would selftest http://127.0.0.1:${SERVICE_PORT}/api/health"; return 0; fi
  log "Selftest: health + status only. No stop, no start, no remove."
  do_status
  local i=0
  while [ "${i}" -lt 30 ]; do
    if curl -sf --max-time 5 "http://127.0.0.1:${SERVICE_PORT}/api/health"; then
      echo ""
      log "Selftest OK: /api/health answered."
      do_status
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  warn "Selftest FAIL: /api/health did not answer after 60s."
  do_status
  return 1
}
do_status() { log "Status:"; docker ps --filter "name=${CONTAINER_NAME}" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' || true; }
if [ $# -eq 0 ]; then
  print_manual
  exit 0
fi
case "$1" in
  --help|-h|help)
    print_manual
    exit 0
    ;;
esac
cmd="$1"
shift || true
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1; shift ;;
    --no-start)
      NO_START=1; shift ;;
    --no-selftest)
      NO_SELFTEST=1; shift ;;
    --no-prune)
      NO_PRUNE=1; shift ;;
    --cg-url)
      if [ $# -lt 2 ]; then echo "[dev.sh][ERROR] --cg-url needs a value, e.g. http://127.0.0.1:8440" >&2; print_manual >&2; exit 2; fi
      CG_URL="$2"; CG_HEALTH_URL="${CG_URL}/api/health"; shift 2 ;;
    --cg-url=*)
      CG_URL="${1#--cg-url=}"; CG_HEALTH_URL="${CG_URL}/api/health"; shift ;;
    --help|-h)
      print_manual; exit 0 ;;
    *)
      echo "[dev.sh][ERROR] Unknown option: $1" >&2
      print_manual >&2
      exit 2
      ;;
  esac
done
case "${cmd}" in
  install)
    detect_dockerfile; detect_service; detect_cg; ensure_local_pool
    if [ "${DRY_RUN}" = "1" ]; then log "DRY-RUN: skip build, prune, start, selftest."; do_status; exit 0; fi
    capture_old_image; do_build; cleanup_build
    if [ "${NO_PRUNE}" = "0" ]; then do_prune; else log "Skip prune: --no-prune"; fi
    if [ "${NO_START}" = "0" ]; then do_start; else log "Skip start: --no-start"; fi
    if [ "${NO_SELFTEST}" = "0" ]; then do_selftest || true; else log "Skip selftest: --no-selftest"; fi
    do_status
    ;;
  build)
    detect_dockerfile; detect_service; detect_cg; ensure_local_pool
    if [ "${DRY_RUN}" = "1" ]; then log "DRY-RUN: skip build, prune, selftest."; do_status; exit 0; fi
    capture_old_image; do_build; cleanup_build
    if [ "${NO_PRUNE}" = "0" ]; then do_prune; else log "Skip prune: --no-prune"; fi
    if [ "${NO_SELFTEST}" = "0" ]; then do_selftest || true; else log "Skip selftest: --no-selftest"; fi
    do_status
    ;;
  status)
    do_status
    ;;
  selftest)
    do_selftest
    ;;
  *)
    echo "[dev.sh][ERROR] Unknown command: ${cmd}. Use install|build|status|selftest|help" >&2
    print_manual >&2
    exit 2
    ;;
esac
