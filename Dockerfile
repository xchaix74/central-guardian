# central-guardian 2.1.0 - ready to use package
# Local first. Internet second. Catch and release.
# Build ONLY via: ./scripts/dev.sh install (generic dev.sh, DC central 04-my-apps)
# DO NOT docker build manually. dev.sh decides, Dockerfile follows.
# CG rules: 1 pool, 1 guardian. Pool is 1 flat folder. DB is light index only.
#
# CONTRACT with scripts/dev.sh (dev.sh decides, Dockerfile follows):
#   dev.sh detects CG -> CG_AVAILABLE=1 = CG OK, dev.sh already sent wheel in build-context
#                       -> CG_AVAILABLE=0 = CG not up, bypass, fly internet (bootstrap)
#   dev.sh passes wheel via build-context -> COPY .cg-build-wheels/ /tmp/cg-wheels/
#   Dockerfile does NOT look for /pool at build time. /pool is a runtime mount, not build-time.
#   Pool is mounted at runtime by DC central as /pool:rw - CG MUST write to pool (fetch, evict, verify). Dockerfile never writes to pool.
#   There is no requirements.txt. Only pyyaml is installed at build time.
#   web/api.py uses pyyaml + Python standard library only.
FROM python:3.12-slim
ARG CG_AVAILABLE=0
ARG CG_VERSION=2.1.0
ENV CG_VERSION=$CG_VERSION
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONPYCACHEPREFIX=/tmp/cg-no-pycache
ENV PORT=8440
ENV HOST=0.0.0.0
ENV PIP_CACHE_DIR=/tmp/pip-cache
ENV HF_HOME=/tmp/hf-cache
ENV HF_HUB_CACHE=/tmp/hf-cache
ENV PIP_NO_INDEX=0
WORKDIR /app
COPY web/ /app/web/
COPY tools/ /app/tools/
COPY config/ /app/config/
COPY README.md LICENSE /app/
COPY .cg-build-wheels/ /tmp/cg-wheels/
RUN if [ "$CG_AVAILABLE" = "1" ]; then \
      echo "CG build: CG OK, install pyyaml from CG wheels in /tmp/cg-wheels"; \
      ls -l /tmp/cg-wheels/; \
      if [ -z "$(ls -A /tmp/cg-wheels/ | grep -v '^\.keep$' 2>/dev/null)" ]; then \
        echo "CG build ERROR: CG_AVAILABLE=1 but /tmp/cg-wheels is empty." >&2; \
        exit 1; \
      fi; \
      pip install --no-cache-dir --no-index --find-links /tmp/cg-wheels pyyaml; \
    else \
      echo "CG build: CG not up (bootstrap), install pyyaml from internet"; \
      pip install --no-cache-dir pyyaml; \
    fi
EXPOSE 8440
VOLUME ["/app/db"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8440/api/health', timeout=3)" || exit 1
CMD ["python3", "web/api.py"]
