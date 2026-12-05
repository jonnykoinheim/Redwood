#!/usr/bin/env bash
# Nightly database backup. Add to crontab:  0 2 * * * /opt/redwood-funding-network/deploy/backup.sh
set -euo pipefail
mkdir -p /var/backups/crm
sudo -u postgres pg_dump crm | gzip > /var/backups/crm/crm-$(date +%F).sql.gz
find /var/backups/crm -name '*.sql.gz' -mtime +30 -delete
