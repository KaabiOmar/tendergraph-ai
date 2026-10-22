#!/usr/bin/env bash
# Vérifie que l'environnement de développement est prêt pour TenderGraph AI.
# Ne modifie rien. N'affiche aucun secret (seulement l'ARN de l'identité AWS).
set -uo pipefail

RED=$'\033[31m'; GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RESET=$'\033[0m'
FAILED=0

ok()   { printf "  %s✔%s %s\n" "$GREEN" "$RESET" "$1"; }
warn() { printf "  %s!%s %s\n" "$YELLOW" "$RESET" "$1"; }
ko()   { printf "  %s✘%s %s\n" "$RED" "$RESET" "$1"; FAILED=1; }

# version_ge A B : vrai si A >= B
version_ge() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n1)" = "$2" ]; }

check_tool() {  # nom, commande, version min, obligatoire(1/0), usage
  local name=$1 cmd=$2 min=$3 required=$4 usage=$5 version
  if ! command -v "${cmd%% *}" >/dev/null 2>&1; then
    if [ "$required" = 1 ]; then ko "$name absent (requis)";
    else warn "$name absent (nécessaire pour : $usage)"; fi
    return
  fi
  version=$(eval "$cmd" 2>&1 | grep -Eo '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n1)
  if [ -z "$version" ]; then warn "$name présent, version illisible"; return; fi
  if version_ge "$version" "$min"; then ok "$name $version (>= $min)";
  elif [ "$required" = 1 ]; then ko "$name $version trop ancien (>= $min requis)";
  else warn "$name $version trop ancien pour : $usage (>= $min)"; fi
}

echo "== Outils requis =="
check_tool "git"            "git --version"            "2.30" 1 "socle"
check_tool "docker"         "docker --version"         "24.0" 1 "socle"
check_tool "docker compose" "docker compose version"   "2.20" 1 "socle"
check_tool "uv"             "uv --version"             "0.5"  1 "socle"
check_tool "terraform"      "terraform version"        "1.11" 1 "socle"
check_tool "aws cli"        "aws --version"            "2.15" 1 "socle"

echo "== Outils requis par certains composants =="
check_tool "java (PySpark)" "java -version"            "17"   0 "Spark"
check_tool "node"           "node --version"           "20"   0 "frontend"

echo "== Python du projet =="
if command -v uv >/dev/null 2>&1; then
  if PY=$(uv python find 3.12 2>/dev/null); then ok "Python 3.12 disponible ($PY)";
  else warn "Python 3.12 absent : lancer 'uv python install 3.12'"; fi
fi

echo "== Docker =="
if docker info >/dev/null 2>&1; then ok "démon Docker joignable";
else ko "démon Docker non joignable (Docker Desktop lancé ?)"; fi

echo "== Fichiers locaux =="
[ -f .env ] && ok ".env présent" || warn ".env absent : cp .env.example .env"

echo "== AWS (lecture seule) =="
PROFILE=${AWS_PROFILE:-tendergraph}
if command -v aws >/dev/null 2>&1; then
  if ARN=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text 2>/dev/null); then
    ok "profil '$PROFILE' authentifié : $ARN"
  else
    ko "profil '$PROFILE' non authentifié (aws configure --profile $PROFILE)"
  fi
  REGION=$(aws configure get region --profile "$PROFILE" 2>/dev/null || true)
  if [ "$REGION" = "eu-west-3" ]; then ok "région du profil : eu-west-3";
  else warn "région du profil = '${REGION:-non définie}' (attendu : eu-west-3)"; fi
fi

echo
if [ "$FAILED" = 0 ]; then
  printf "%sEnvironnement prêt.%s\n" "$GREEN" "$RESET"
else
  printf "%sDes prérequis manquent (✘ ci-dessus).%s\n" "$RED" "$RESET"
fi
exit "$FAILED"
