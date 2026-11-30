#!/bin/bash
# backup.sh - Backup seluruh folder CG - FULL
# Folder: /opt/04-my-apps/central-guardian sahaja
# Output: backups/cg-full-<tarikh>.tar.gz
# Pool TIDAK masuk sini - pool duduk luar, di ../cg-cache/pool
set -e
CDIR="$(cd "$(dirname "$0")/.." && pwd)"
DATE="$(date +%Y%m%d-%H%M%S)"
OUT="$CDIR/backups/cg-full-$DATE.tar.gz"
mkdir -p "$CDIR/backups"
tar -czf "$OUT" --exclude="backups" --exclude="__pycache__" --exclude="*.pyc" \
  -C "$(dirname "$CDIR")" \
  central-guardian \
  2>&1 | tee /tmp/cg-backup-baru.log
echo "=== ZIP DAH ADA KE TAK? - check sini saja ===" | tee -a /tmp/cg-backup-baru.log
ls -lh "$OUT" 2>&1 | tee -a /tmp/cg-backup-baru.log
