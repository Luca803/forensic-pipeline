#!/usr/bin/env bash
# Scorciatoia per lanciare gli script, la UI, la REST API e il motore dentro Docker.
# Uso:
#   ./run.sh <modulo>/<script>.py      es: ./run.sh mobile_readers/ufdr.py
#   ./run.sh e01                         la pipeline E01 completa (3 passi, in ordine)
#   ./run.sh app                         l'APP (NiceGUI) nel browser: http://127.0.0.1:8080
#   ./run.sh api                         la REST API FastAPI: http://127.0.0.1:8000/docs
#   ./run.sh motore <comando> [args...]  la CLI del motore (`python -m app.motore`)
#   ./run.sh shell                       una shell bash dentro il container
# Tika parte da solo quando serve (lo gestisce estrai_testo.py): nessun comando in piu'.
set -euo pipefail
cd "$(dirname "$0")"

run() { docker compose run --rm app python3 "/app/src/$1" "${@:2}"; }

case "${1:-}" in
  "" )
    echo "Uso: ./run.sh <modulo>/<script>.py | e01 | app | api | motore | shell"
    echo "es:  ./run.sh mobile_readers/ufdr.py"
    echo "     TIR_TES_API_KEY=\"chiave-locale\" ./run.sh api"
    echo "     ./run.sh motore scopri /app/test_data/01_dischi"
    ;;
  app )
    mkdir -p casi-docker                       # i casi prodotti restano qui sull'host
    echo "App su http://127.0.0.1:8080  (Ctrl-C per fermare)"
    docker compose up webapp
    ;;
  api )
    mkdir -p casi-docker
    if [ -z "${TIR_TES_API_KEY:-}" ]; then
      echo "Avviso: TIR_TES_API_KEY non impostata (le richieste autenticate restituiranno 401)." >&2
      echo "Esempio: TIR_TES_API_KEY=\"chiave-locale\" ./run.sh api" >&2
    fi
    echo "REST API su http://127.0.0.1:8000  (Swagger: http://127.0.0.1:8000/docs, Ctrl-C per fermare)"
    docker compose up api
    ;;
  motore )
    docker compose run --rm app python3 -m app.motore "${@:2}"
    ;;
  shell )
    docker compose run --rm app bash
    ;;
  e01 )
    run e01_readers/scopri_evidenze.py
    run e01_readers/e01_reader.py
    run e01_readers/estrai_testo.py
    ;;
  * )
    run "$@"
    ;;
esac
