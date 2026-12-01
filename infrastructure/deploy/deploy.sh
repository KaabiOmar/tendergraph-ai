#!/usr/bin/env bash
# =============================================================================
# Déploie sur l'instance de démonstration la version du dépôt présente dans
# /opt/tendergraph/app. Lancé en root, à la main (Session Manager) ou par le
# workflow GitHub « Deploy » (ssm:SendCommand), après `git checkout` du commit voulu.
# =============================================================================
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/tendergraph/app}"
APP_UID=10001 # utilisateur « app » de l'image Python (infrastructure/docker/python/Dockerfile)
cd "$APP_DIR"

echo "== Version : $(git log -1 --format='%h %s')"

bash infrastructure/deploy/render-env.sh

# Données sur le disque de l'instance, écrites par les conteneurs (utilisateur non
# root) et lues par la sauvegarde nocturne. Les fichiers restaurés depuis S3
# appartiennent à root : on les rend au propriétaire des conteneurs.
install -d -o "$APP_UID" -g "$APP_UID" data data/lake data/private data/models
chown -R "$APP_UID:$APP_UID" data

docker compose build --pull
docker compose up -d --remove-orphans --wait --wait-timeout 600
docker image prune -f >/dev/null
docker compose ps
