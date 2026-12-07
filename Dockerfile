# Ambiente riproducibile del prototipo: Python 3.11 + librerie forensi (pytsk3, dfVFS, libyal),
# Java + server Tika, cryptsetup (per LUKS2). CODICE e DATI non stanno nell'immagine: src/ e
# test_data/ si montano come volumi (vedi docker-compose.yml), cosi' le modifiche ai .py sono
# immediate e gli output finiscono direttamente in src/<modulo>/output/ sull'host.
FROM python:3.11-slim-bookworm

# --- strumenti di sistema ---
#  build-essential + *-dev : per compilare pytsk3 e i binding libyal (libewf, libbde, ...)
#  libmagic1               : runtime di python-magic (riconoscimento dei formati)
#  cryptsetup              : apertura LUKS2 (processo esterno, oggi unico "rosso" in matrice)
#  openjdk-17-jre-headless : runtime Java per il server Tika
#  curl/ca-certificates    : per scaricare il jar di Tika
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential zlib1g-dev libssl-dev libbz2-dev liblzma-dev \
        libmagic1 cryptsetup \
        sleuthkit foremost \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-ita \
        openjdk-17-jre-headless \
        curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# --- server Tika (jar ~76 MB, scaricato una volta e incluso nell'immagine) ---
ENV TIKA_VERSION=3.3.2
RUN mkdir -p /opt/tika && \
    curl -fsSL -o /opt/tika/tika-server.jar \
      https://repo1.maven.org/maven2/org/apache/tika/tika-server-standard/${TIKA_VERSION}/tika-server-standard-${TIKA_VERSION}.jar

# estrai_testo.py legge queste due variabili: con TIKA_SERVER_JAR impostata avvia Tika DA SOLO
# quando serve (e lo ferma a fine lavoro). Nessun comando Tika da dare a mano.
ENV TIKA_SERVER_JAR=/opt/tika/tika-server.jar \
    TIKA_URL=http://localhost:9998

# --- dipendenze Python (via pip + requirements.txt, allineato al virtualenv locale) ---
ENV PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src
WORKDIR /app
# prima solo i manifest: se non cambiano, lo strato con le dipendenze resta in cache tra i build
COPY requirements-core.txt requirements.txt ./
RUN pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt

# Utente non-root per esecuzione forense isolata
RUN groupadd --gid 10001 forense \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash forense \
    && mkdir -p /app /home/forense/casi-forensi \
    && chown -R forense:forense /app /opt/tika /home/forense
ENV HOME=/home/forense
USER forense

# src/ e test_data/ arrivano come VOLUMI a runtime: niente COPY del codice, niente rebuild per editare i .py
CMD ["bash"]
