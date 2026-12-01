#!/usr/bin/env bash
# =============================================================================
# Écrit le .env de l'instance de démonstration à partir de SSM Parameter Store.
# Les secrets ne passent jamais par Git, Terraform ni user_data : ce script ne
# contient que des noms. Droits : ssm:GetParametersByPath sur PARAM_PATH (rôle de
# l'instance, module Terraform `iam`).
#
# Paramètres attendus sous PARAM_PATH (docs/architecture/05-plan-deploiement-aws.md, étape 5) :
#   POSTGRES_PASSWORD   SecureString  lettres, chiffres, - et _ seulement (inséré dans une URL)
#   EXPORT_SIGNING_KEY  SecureString  python -c "import secrets; print(secrets.token_hex(32))"
#   DOMAIN              String        nom public servi en HTTPS (ex. demo.exemple.fr)
#   HTTP_USER_AGENT     String        identification auprès des API publiques (contact équipe)
#   DEMO_USER_PASSWORD  SecureString  facultatif
#   COMPOSE_PROFILES    String        facultatif ; « collect » lance la collecte planifiée
#   REFRESH_EVERY_SECONDS String      facultatif ; défaut 21600 (6 h)
# =============================================================================
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/tendergraph/app}"
PARAM_PATH="${PARAM_PATH:-/tendergraph/dev}"
LOG_GROUP="${LOG_GROUP:-/tendergraph-dev/app}"
REGION="${AWS_REGION:-eu-west-3}"

declare -A param=()
while IFS=$'\t' read -r name value; do
  [[ -n "$name" ]] && param["${name##*/}"]="$value"
done < <(aws ssm get-parameters-by-path --region "$REGION" --path "$PARAM_PATH" \
  --with-decryption --query 'Parameters[].[Name,Value]' --output text)

for required in POSTGRES_PASSWORD EXPORT_SIGNING_KEY DOMAIN HTTP_USER_AGENT; do
  if [[ -z "${param[$required]:-}" ]]; then
    echo "Paramètre manquant : $PARAM_PATH/$required" >&2
    exit 1
  fi
done
if [[ ! "${param[POSTGRES_PASSWORD]}" =~ ^[A-Za-z0-9_-]{16,}$ ]]; then
  echo "POSTGRES_PASSWORD : au moins 16 caractères parmi A-Z a-z 0-9 - _" >&2
  exit 1
fi
for key in "${!param[@]}"; do
  if [[ "${param[$key]}" == *"'"* ]]; then
    echo "$key : l'apostrophe n'est pas acceptée dans le .env" >&2
    exit 1
  fi
done

umask 077
tmp="$(mktemp "$APP_DIR/.env.XXXXXX")"
{
  echo "# Généré par infrastructure/deploy/render-env.sh le $(date -u +%FT%TZ) : ne pas éditer"
  echo "COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml:docker-compose.aws.yml"
  echo "COMPOSE_PROFILES='${param[COMPOSE_PROFILES]:-}'"
  echo "AWS_REGION=$REGION"
  echo "LOG_GROUP=$LOG_GROUP"
  echo "POSTGRES_USER=tendergraph"
  echo "POSTGRES_DB=tendergraph"
  echo "POSTGRES_PASSWORD='${param[POSTGRES_PASSWORD]}'"
  echo "EXPORT_SIGNING_KEY='${param[EXPORT_SIGNING_KEY]}'"
  echo "DOMAIN='${param[DOMAIN]}'"
  echo "CORS_ORIGINS='https://${param[DOMAIN]}'"
  echo "HTTP_USER_AGENT='${param[HTTP_USER_AGENT]}'"
  echo "DEMO_USER_PASSWORD='${param[DEMO_USER_PASSWORD]:-}'"
  echo "REFRESH_EVERY_SECONDS=${param[REFRESH_EVERY_SECONDS]:-21600}"
} > "$tmp"
mv -f "$tmp" "$APP_DIR/.env"
echo ".env écrit ($APP_DIR/.env) depuis $PARAM_PATH"
