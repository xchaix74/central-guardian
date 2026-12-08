# central-guardian 3.1.0 - ready to use package
# Local first. Internet second. Catch and release.
# Build ONLY via: ./scripts/dev.sh install (generic dev.sh, DC central 04-my-apps)
# DO NOT docker build manually. dev.sh decides, Dockerfile follows.
# CG rules: 1 pool, 1 guardian. Pool is 1 flat folder. DB is light index only.
# 1 local pool only: .cg-local-pool. No other local pool.
#
# CONTRACT with scripts/dev.sh - Resolusi baru hari ini:
#   dev.sh only reads Dockerfile. dev.sh does NOT fetch. dev.sh does NOT know pip, versions, index-url, distro, pool contents.
#   dev.sh detects CG -> CG_AVAILABLE=1 = CG OK, CG_AVAILABLE=0 = CG not up, bypass, fly internet (bootstrap)
#   dev.sh passes CG_AVAILABLE as build-arg only. dev.sh does NOT pass wheels in build-context.
#   Dockerfile is brain. Dockerfile calls external files like requirements-lock.yaml, requirements.txt, toml.
#   Dockerfile + pip decides exactly what file cg-fetch must pickup. cg-fetch only takes exactly ==.
#   If Dockerfile or requirements-lock.yaml has >=, pip decides 100% what name to fetch and gives link if file not in pool.
#   Dockerfile COPY .cg-local-pool/ /tmp/cg-local-pool/ - 1 local pool only for build-context.
#   Dockerfile does NOT look for /pool at build time. /pool is runtime mount, not build-time.
#   Pool is mounted at runtime by DC central as /pool:rw - CG MUST write to pool (fetch, evict, verify). Dockerfile never writes to pool.
#   web/api.py uses pyyaml + Python standard library only.
FROM python:3.12-slim
ARG CG_AVAILABLE=0
ARG CG_VERSION=3.1.0
ENV CG_VERSION=$CG_VERSION
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY web/ /app/web/
COPY tools/ /app/tools/
COPY config/ /app/config/
COPY core/ /app/core/
COPY README.md LICENSE /app/
COPY scripts/ /app/scripts/
COPY Dockerfile /app/Dockerfile
COPY .cg-local-pool/ /tmp/cg-local-pool/
COPY requirements-lock.yaml /tmp/requirements-lock.yaml
RUN if [ "$CG_AVAILABLE" = "1" ]; then \
      echo "CG build: CG OK, pip decides, cg-fetch takes exactly =="; \
      ls -l /tmp/cg-local-pool/; \
      cat /tmp/requirements-lock.yaml; \
      python3 tools/cg-fetch.py --type wheels --lock /tmp/requirements-lock.yaml --out /tmp/cg-local-pool --pool /tmp/cg-local-pool --python-version 3.12; \
      ls -l /tmp/cg-local-pool/; \
      pip install --no-index --find-links /tmp/cg-local-pool -r /tmp/requirements-lock.yaml; \
    else \
      echo "CG build: CG not up, install from internet (bootstrap)"; \
      pip install -r /tmp/requirements-lock.yaml; \
    fi
EXPOSE 8440
CMD ["python3", "-u", "web/api.py"]
