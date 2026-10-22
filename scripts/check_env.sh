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

check_tool() {  # nom, commande de version, version minimale, obligatoire(1/0), sprint
  local name=$1 cmd=$2 min=$3 required=$4 sprint=$5 version
  if ! command -v "${cmd%% *}" >/dev/null 2>&1; then
    if [ "$required" = 1 ]; then ko "$name absent (requis dès le Sprint 0)";
    else warn "$name absent (nécessaire au $sprint)"; fi
    return
  fi
  version=$(eval "$cmd" 2>&1 | grep -Eo '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n1)
  if [ -z "$version" ]; then warn "$name présent, version illisible"; return; fi
  if version_ge "$version" "$min"; then ok "$name $version (>= $min)";
  elif [ "$required" = 1 ]; then ko "$name $version trop ancien (>= $min requis)";
  else warn "$name $version trop ancien pour le $sprint (>= $min)"; fi
}

echo "== Outils requis (Sprint 0) =="
check_tool "git"            "git --version"            "2.30" 1 "Sprint 0"
check_tool "docker"         "docker --version"         "24.0" 1 "Sprint 0"
check_tool "docker compose" "docker compose version"   "2.20" 1 "Sprint 0"
check_tool "uv"             "uv --version"             "0.5"  1 "Sprint 0"
check_tool "terraform"      "terraform version"        "1.11" 1 "Sprint 0"
check_tool "aws cli"        "aws --version"            "2.15" 1 "Sprint 0"

echo "== Outils requis plus tard =="
check_tool "java (PySpark)" "java -version"            "17"   0 "Sprint 3"
check_tool "node"           "node --version"           "20"   0 "Sprint 6"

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
  printf "%sEnvironnement prêt pour le Sprint 0.%s\n" "$GREEN" "$RESET"
else
  printf "%sDes prérequis manquent (✘ ci-dessus).%s\n" "$RED" "$RESET"
fi
exit "$FAILED"
