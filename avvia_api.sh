#!/usr/bin/env bash
# Avvia la REST API FastAPI forense (tir-tes-api / app.api.cli) in locale senza Docker.
# Cerca il virtualenv attivo ($VIRTUAL_ENV), .venv/ o venv/ in progetto, poi Poetry.
# Uso:
#   TIR_TES_API_KEY="la-tua-chiave" ./avvia_api.sh
#   ./avvia_api.sh --host 127.0.0.1 --port 8000 --allow-unauthenticated
set -euo pipefail
QUI="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$QUI"

export PYTHONPATH="$QUI/src${PYTHONPATH:+:$PYTHONPATH}"
if [ -z "${TIKA_SERVER_JAR:-}" ] && [ -f "$QUI/tools/tika/tika-server-standard-3.3.2.jar" ]; then
    export TIKA_SERVER_JAR="$QUI/tools/tika/tika-server-standard-3.3.2.jar"
fi

if [ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ]; then
    exec "$VIRTUAL_ENV/bin/python" -m app.api.cli "$@"
elif [ -x "$QUI/.venv/bin/python" ]; then
    exec "$QUI/.venv/bin/python" -m app.api.cli "$@"
elif [ -x "$QUI/venv/bin/python" ]; then
    exec "$QUI/venv/bin/python" -m app.api.cli "$@"
elif command -v poetry >/dev/null 2>&1; then
    exec poetry run python -m app.api.cli "$@"
fi

echo "Errore: nessun ambiente virtuale trovato (.venv/ o venv/) e 'poetry' non disponibile." >&2
echo "Crea un virtualenv ed installa le dipendenze con:" >&2
echo "  python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt" >&2
exit 1
