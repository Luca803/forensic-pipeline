#!/usr/bin/env bash
# Avvia l'app forense (src/app) in finestra desktop nativa; se manca il backend webview
# ripiega da sola sul browser (http://localhost:8080). Usa il Python della .venv in-progetto,
# cosi' funziona anche lanciata dal menu applicazioni (dove 'poetry' potrebbe non essere nel PATH).
#   APP_NATIVE=0 ./avvia_app.sh   forza l'apertura nel browser
set -euo pipefail
QUI="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$QUI"
export PYTHONPATH="$QUI/src${PYTHONPATH:+:$PYTHONPATH}"
if [ -z "${TIKA_SERVER_JAR:-}" ] && [ -f "$QUI/tools/tika/tika-server-standard-3.3.2.jar" ]; then
    export TIKA_SERVER_JAR="$QUI/tools/tika/tika-server-standard-3.3.2.jar"
fi

if [ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ]; then
    exec "$VIRTUAL_ENV/bin/python" -m app.ui.app "$@"
elif [ -x "$QUI/.venv/bin/python" ]; then
    exec "$QUI/.venv/bin/python" -m app.ui.app "$@"
elif [ -x "$QUI/venv/bin/python" ]; then
    exec "$QUI/venv/bin/python" -m app.ui.app "$@"
elif command -v poetry >/dev/null 2>&1; then
    exec poetry run python -m app.ui.app "$@"
fi

echo "Errore: nessun ambiente virtuale trovato (.venv/ o venv/) e 'poetry' non disponibile." >&2
echo "Crea un virtualenv ed installa le dipendenze con:" >&2
echo "  python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt" >&2
exit 1
