#!/usr/bin/env bash
# Avvia lo stack della demo: API REST (:8000) + SPA Vue servita da nginx (:8080).
# Uso:  ./avvia.sh            (chiave API = "demo")
#       TIR_TES_API_KEY=xxx ./avvia.sh
# Spegnere:  docker compose down
set -euo pipefail
cd "$(dirname "$0")"

export TIR_TES_API_KEY="${TIR_TES_API_KEY:-demo}"

# 1) il demone Docker dev'essere attivo
if ! docker info >/dev/null 2>&1; then
  echo "✗ Docker non è attivo: avvia Docker Desktop / il servizio docker e riprova."
  exit 1
fi

# 2) su API + SPA (niente 'webapp': userebbe la stessa porta 8080 della SPA)
echo "▶ Avvio API + SPA…"
docker compose up -d api webui

# 3) attendi che l'API risponda
printf "⏳ Attendo l'API"
for _ in $(seq 1 60); do
  if [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health 2>/dev/null || true)" = "200" ]; then
    ok=1; break
  fi
  printf "."; sleep 1
done
echo

if [ "${ok:-0}" = "1" ]; then
  echo "✓ Pronto."
  echo "  SPA:  http://localhost:8080     (chiave API: ${TIR_TES_API_KEY})"
  echo "  API:  http://localhost:8000/health"
  echo "  Spegnere:  docker compose down"
else
  echo "✗ L'API non ha risposto in tempo. Controlla:  docker compose logs api"
  exit 1
fi
