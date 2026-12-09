# Read-only forensic pipeline

*From forensic image to indexable data.*

A read-only digital-forensics toolkit that turns heterogeneous digital evidence into a searchable,
exportable dataset. It **discovers**, **opens in read-only mode** and **extracts content, artifacts
and timelines** from disk images, email archives, mobile backups and extractions, application
databases, media files and mixed folders — then indexes the results in **SQLite + FTS5** and exports
them to **JSONL / Markdown** with **SHA-256** verification.

> **Python package:** `tir_tes` · **REST API console script:** `tir-tes-api` · **engine:**
> [`src/app/motore/`](src/app/motore/).

_This repository is a university internship project by Luca Marinelli._

The project is built around a single shared engine ([`src/app/motore/`](src/app/motore/)) exposed
through five interchangeable usage modes, so the same forensic logic can be driven from a web UI, a
library, an HTTP API or the command line.

> **Design goals:** read-only access to evidence, format recognition by signature (not by file
> extension), per-item error isolation, and license-clean dependencies (copyleft tools are only ever
> invoked as external processes). See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Table of contents

1. [What it does / what it does not do](#1-what-it-does--what-it-does-not-do)
2. [Usage modes](#2-usage-modes)
3. [Installation and startup](#3-installation-and-startup)
4. [Python SDK (`tir_tes`) and REST API (`tir-tes-api`)](#4-python-sdk-tir_tes-and-rest-api-tir-tes-api)
5. [Command-line engine (`app.motore`) and module scripts](#5-command-line-engine-appmotore-and-module-scripts)
6. [Test data](#6-test-data)
7. [Output and case layout](#7-output-and-case-layout)
8. [Security and forensic integrity](#8-security-and-forensic-integrity)
9. [Documentation](#9-documentation)
10. [License](#10-license)

---

## 1. What it does / what it does not do

**It does:**

- Recognize evidence **by signature**, open it read-only and build a file/folder **tree**.
- Extract **document text**, **media metadata** (EXIF/GPS, perceptual hashes, optional OCR / vision
  model captions, HEIC), **application databases** (chat, calls, locations, app usage, health),
  **Windows artifacts** (Registry, Event Log, Prefetch, LNK, Amcache, SRUM, JumpLists, ShellBags,
  Recycle Bin, browser history), **email** (PST/OST) and **mobile** extractions (iOS/Android
  backups, full-filesystem extractions, Cellebrite UFDR).
- Access **encrypted** volumes when the key/password is supplied (BitLocker, LUKS1/2, FileVault/APFS,
  encrypted iOS backups, Android `.ab`).
- Recover **deleted records** from SQLite databases (free-list / unallocated page carving) and carve
  files from unallocated space.
- Index everything in SQLite + FTS5 and **export** a reproducible dataset (JSONL + Markdown +
  SHA-256 manifest) suitable for downstream indexing / retrieval.

**It does not do** (by design or current scope):

- It does **not acquire** evidence — images and extractions are assumed to already exist, and
  decryption keys/passwords are assumed to be provided.
- It does **not break encryption** — without the correct key/password, encrypted data stays closed.
- It does not yet handle every container format, nor every messaging platform on every OS.

The full, honest list of supported formats and extractable data is in
[`docs/FORMATS.md`](docs/FORMATS.md); the known limits and non-goals are in
[`docs/LIMITATIONS.md`](docs/LIMITATIONS.md); encryption coverage is in
[`docs/ENCRYPTION.md`](docs/ENCRYPTION.md).

---

## 2. Usage modes

All modes share the same engine in [`src/app/motore/`](src/app/motore/) and never duplicate the
readers.

| Mode | Entry point | Notes |
|---|---|---|
| **Web SPA (Vue 3 + Quasar)** | `webui/` served by nginx | Single-page app that consumes **only** the REST API; recommended UI. |
| **Desktop/web UI (NiceGUI)** | [`src/app/ui/app.py`](src/app/ui/app.py) | 4-step UI — *legacy*, superseded by the SPA. |
| **Python SDK (`tir_tes`)** | [`ForensicsClient`](src/tir_tes/__init__.py) | Embeddable high-level API with async jobs (`pause`/`stop`/`resume`). |
| **REST API (`tir-tes-api`)** | [`src/app/api/server.py`](src/app/api/server.py) | FastAPI service with OpenAPI docs at `/docs`. |
| **CLI + module scripts** | `python -m app.motore`, `src/*_readers/`, `src/artefatti/` | Scriptable engine and standalone readers. |

---

## 3. Installation and startup

Three equivalent ways to run the project.

### Option A — Docker (recommended, fully reproducible)

A Python 3.11 container with `requirements.txt`, `libmagic1`, `sleuthkit`, `foremost`,
`tesseract-ocr`, OpenJDK + an Apache Tika server and `cryptsetup`. It runs as a non-root user
(`forense`), binds ports only on `127.0.0.1` and mounts `test_data/` read-only (`:ro`).

Prerequisite: **Docker** with the **Compose** plugin.

```bash
docker compose build          # builds the tir-tes:latest image (requirements.txt + Java/Tika)
```

Shortcuts via [`./run.sh`](run.sh):

```bash
./run.sh app                            # NiceGUI UI on http://127.0.0.1:8080
TIR_TES_API_KEY="key" ./run.sh api      # REST API on http://127.0.0.1:8000 (/docs)
./run.sh motore scopri /app/test_data/01_dischi   # forensic engine CLI inside the container
./run.sh mobile_readers/ufdr.py         # a single script (path relative to src/)
./run.sh shell                          # interactive bash shell (non-root user)
```

**Recommended: the Vue SPA.** Two containers — `api` (FastAPI) and `webui` (nginx serving the built
SPA and reverse-proxying `/api`). Only `webui` is published on `127.0.0.1:8080` (same origin → no
CORS):

```bash
chmod 777 casi-docker                                  # once: cases are written by the non-root container (uid 10001)
docker compose build webui                             # builds the SPA (node -> nginx stage)
TIR_TES_API_KEY="demo" docker compose up -d api webui  # start api + SPA
# open http://127.0.0.1:8080 and log in with the key you set (demo)
docker compose down                                    # stop
```

Notes:
- `src/` and `test_data/` (`:ro`) are mounted as volumes: `.py` changes on the host are picked up
  without rebuilding. Rebuild only when **dependencies** change.
- Cases created by the API/SPA persist on the host under `./casi-docker/` (gitignored).
- Point evidence outside `./test_data` with `TIR_TES_EVIDENZE` in a `.env` file (see
  [`.env.example`](.env.example)). Symlinks escaping the mounted folder are blocked by the security
  jail.
- Tika and `cryptsetup` (LUKS2 included) are ready in the container; **Plaso** is not (it would
  require Docker-in-Docker).

### Option B — Poetry on the host

- **Python ≥ 3.11** and **Poetry**.
- System tools (e.g. Debian/Ubuntu or Arch Linux): `libewf`, `libbde`, `sleuthkit`, `libpst`,
  `cryptsetup`, `libmagic`. Full registry in [`docs/LIBRARIES.md`](docs/LIBRARIES.md).

```bash
poetry install                # creates the in-project .venv (see poetry.toml)
```

### Option C — Virtualenv + `pip` (no Docker, no Poetry)

Runs the whole pipeline, the SDK, the REST API and the NiceGUI UI in a plain virtualenv
(Python ≥ 3.11).

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip

# Full install (disk images E01/VMDK/NTFS/PST + mobile + SDK + REST API + UI):
pip install -r requirements.txt

# Or a lightweight pure-Python install (SDK, API, UI, mobile, archives, local folders;
# without the C bindings for disk images):
# pip install -r requirements-core.txt

# Optional — test suite and native Qt desktop window:
# pip install -r requirements-dev.txt
# pip install -r requirements-desktop.txt

# Register the packages in editable mode (tir_tes, app, ...) and the tir-tes-api console script:
pip install --no-deps -e .
```

System prerequisites for full parity (optional external tools) — Debian/Ubuntu:

```bash
sudo apt-get update && sudo apt-get install -y \
  build-essential zlib1g-dev libssl-dev libbz2-dev liblzma-dev \
  libmagic1 sleuthkit foremost tesseract-ocr tesseract-ocr-eng tesseract-ocr-ita \
  openjdk-17-jre-headless cryptsetup
```

Quick local start:

```bash
# REST API (pick a strong key; --allow-unauthenticated only for local dev):
TIR_TES_API_KEY="local-key" ./avvia_api.sh

# NiceGUI UI (native window, or browser with APP_NATIVE=0):
./avvia_app.sh

# Test suite (requires requirements-dev.txt):
pytest
```

**Apache Tika** (optional, only for Office / OLE2 / embedded objects) — with Docker it is already in
the image; otherwise install OpenJDK and fetch the jar once:

```bash
mkdir -p tools/tika
curl -L -o tools/tika/tika-server-standard-3.3.2.jar \
  https://repo1.maven.org/maven2/org/apache/tika/tika-server-standard/3.3.2/tika-server-standard-3.3.2.jar
```

`./avvia_api.sh` and `./avvia_app.sh` detect the jar in `tools/tika/` automatically.

---

## 4. Python SDK (`tir_tes`) and REST API (`tir-tes-api`)

The public [`tir_tes`](src/tir_tes/__init__.py) package exposes a high-level API fully decoupled from
the UI, to embed the pipeline in external software. It supports single files/images, mobile backups,
archives and **mixed folders / loose files** (`fs_dir`), with asynchronous job control (`pause`,
`stop`, `resume` with checkpoints persisted in SQLite).

```python
from tir_tes import ForensicsClient, PipelineConfig, SearchFilters

client = ForensicsClient(
    cases_root="./cases",
    allowed_input_roots=["./test_data"],
)
case = client.create_case("Demo investigation", case_id="demo-01")

cfg = PipelineConfig(
    extract_document_text=True,
    compute_hashes=True,
    passwords={"test_data/02_cifrati/apfs_encrypted.dmg": "apfs-TEST"},
    auto_export=True,
)
job = client.start_pipeline("demo-01", "./test_data/06_media", cfg)
status = client.wait_for_job("demo-01", job.job_id, timeout=120)

res = client.search_records("demo-01", query="GPS", filters=SearchFilters(estrattore="media"), limit=50)
export = client.export_case("demo-01", include_structure=True, include_content=True)
print(status.state, res.total, export.sha256)
```

### REST endpoints (`src/app/api/server.py`)

Every endpoint except `/health` requires `Authorization: Bearer <key>` or `X-API-Key: <key>`,
configured via `TIR_TES_API_KEY` (comma-separated for multiple keys). Interactive OpenAPI docs at
`/docs` (and `/openapi.json`).

| Method & path | Description |
|---|---|
| `GET /health` | Service status (unauthenticated) |
| `POST /cases` · `GET /cases` · `GET /cases/{case_id}` | Create, list and inspect cases |
| `GET /cases/{case_id}/evidence` | Evidence discovered in the case |
| `GET /cases/{case_id}/files` | Filterable file inventory (`evidence_id`, `category`, `deleted_only`, `useful_only`, `limit`, `offset`) |
| `GET /cases/{case_id}/records` | FTS5 search / filters over records (`q`, `tipo_record`, `tipi`, `evidenza_id`, `estrattore`, `app`, `interlocutore`, `data_da`, `data_a`, `direzione`, `con_allegati_media`, `solo_cancellati`) |
| `GET /cases/{case_id}/artifacts/{relative_path}` | Safe read of carved artifacts or extracted media |
| `POST /cases/{case_id}/jobs` · `GET …/jobs` · `GET …/jobs/{job_id}` | Start pipeline (`202 Accepted`), list jobs, poll progress |
| `POST /cases/{case_id}/jobs/{job_id}/{pause,stop,resume}` | Cooperative pause, controlled stop, resume from checkpoint |
| `POST /cases/{case_id}/exports` · `GET …/exports/{export_id}` | Generate an export (JSONL + Markdown + SHA-256) and read its `manifest.json` |
| `GET /cases/{case_id}/exports/{export_id}/files/{filename}` | Download an exported file |

### Key environment variables

| Variable | Default / purpose |
|---|---|
| `TIR_TES_API_KEY` | Key (or comma-separated list) for the REST API; empty denies access unless `--allow-unauthenticated` |
| `TIR_TES_API_HOST` · `TIR_TES_API_PORT` | API bind (`127.0.0.1` · `8000`) |
| `TIR_TES_CASES_ROOT` | Root directory for API-managed cases |
| `TIR_TES_ALLOWED_INPUT_ROOTS` | Allowed input roots, `os.pathsep`-separated |
| `APP_HOST` · `APP_NATIVE` · `APP_ALLOWED_ROOTS` | NiceGUI UI configuration |
| `APP_MAX_FILE_BYTES` · `APP_MAX_AB_BYTES` · `APP_MAX_IMAGE_PIXELS` · `APP_TIKA_WRITE_LIMIT` | Anti-OOM / decompression-bomb limits |
| `TIKA_SERVER_JAR` · `TIKA_URL` | Tika jar path and server URL |
| `OCR_ENGINE` · `OLLAMA_URL` · `OLLAMA_VLM` | OCR engine (`tesseract`/`easyocr`) and Ollama vision-model endpoint |
| `CARVING_BLKLS` · `CARVING_FOREMOST` · `CARVING_MAX_UNALLOC_BYTES` | `blkls`/`foremost` paths and unallocated-space limit |
| `PLASO_LOG2TIMELINE` · `PLASO_PSORT` · `PLASO_DOCKER_IMAGE` | Plaso executables (separate venv) or Docker image |

---

## 5. Command-line engine (`app.motore`) and module scripts

```bash
python -m app.motore scopri test_data/01_dischi
python -m app.motore inventario test_data/02_cifrati/apfs_encrypted.dmg --password apfs-TEST
python -m app.motore estrai test_data/05_mobile/.../test.ufdr --caso /tmp/case
python -m app.motore cerca --caso /tmp/case --testo "test"
python -m app.motore esporta /tmp/case --out /tmp/export --struttura --contenuto
```

Standalone module scripts print the tree/summary and save a JSONL inventory under
`src/<module>/output/`. Without Docker, run them with `PYTHONPATH=src python src/<module>/<script>.py`.
Examples:

```bash
PYTHONPATH=src python src/e01_readers/scopri_evidenze.py        # recognize disk formats by signature
PYTHONPATH=src python src/disk_readers/dfvfs_reader.py          # generic disks via dfVFS
PYTHONPATH=src python src/mobile_readers/ufdr.py                # Cellebrite UFDR
PYTHONPATH=src python src/email_readers/pst_reader.py --pst test_data/03_email/nromanoff.pst
PYTHONPATH=src python src/media_readers/interpreta_media.py test_data/06_media --no-vlm
PYTHONPATH=src python src/artefatti/analizza.py --help          # Windows artifacts (+ optional Plaso)
```

---

## 6. Test data

Samples are **not stored in git** (only the folder structure, via `.gitkeep`). Fetch them from their
public upstream sources with [`./download_test_data.sh`](download_test_data.sh):

```bash
./download_test_data.sh                      # 'full' profile (~290 MB)
./download_test_data.sh --profile light      # ~90 MB (drops the 3 files > 50 MB)
./download_test_data.sh --profile minimal    # ~30 MB (one sample per category)
./download_test_data.sh --verify             # verify SHA-256 integrity
```

```
test_data/01_dischi/     desktop disk images (E01, raw, vhdx, vmdk, qcow2, GPT, LVM, VSS…)
test_data/02_cifrati/    encrypted volumes (BitLocker, LUKS1/2, APFS)
test_data/03_email/      Outlook PST archives
test_data/04_chat/       WhatsApp databases, plaintext and encrypted (crypt14/crypt15)
test_data/05_mobile/     iOS/Android backups, full-filesystem extractions, UFDR
test_data/06_media/      images with EXIF/GPS, Office documents, loose Windows artifacts
```

Passwords of the encrypted samples the script downloads: `bdetogo.raw` = `bde-TEST`,
`luks1.raw` / `luks2.raw` = `luksde-TEST`, `apfs_encrypted.dmg` = `apfs-TEST`,
`android_backup/backup2.ab` = `123456`. These are public test vectors only.

---

## 7. Output and case layout

1. **Standalone scripts** write to `src/<module>/output/` (gitignored).
2. **UI, CLI, SDK and REST API** create a deterministic case folder (default `~/casi-forensi/<case_id>/`
   locally, `./casi-docker/<case_id>/` in Docker, or `--cases-root`):
   - `caso.sqlite` — evidence, inventory, extracted records, FTS5 index and a persistent `jobs`
     table (with `pause`/`stop`/`resume` checkpoints);
   - `artifacts/` — carved files, attachments and extracted media;
   - `exports/<export_id>/` — `documenti.jsonl`, `albero.md` and `manifest.json` with SHA-256 hashes;
   - `case_audit.log` — structured log of forensic operations on the case.

---

## 8. Security and forensic integrity

- **Read-only on evidence:** centralized read-only SQLite access (`mode=ro&immutable=1`, so no WAL
  checkpoint or `-shm` file is ever created on the evidence), Docker `test_data` volumes mounted
  `:ro`, non-root container.
- **Web/API isolation and path protection:** NiceGUI and FastAPI listen on `127.0.0.1` by default,
  fail-closed REST API with constant-time Bearer/`X-API-Key` verification, file picker and API
  guarded against path traversal (`allowed_input_roots`, ID regex, `commonpath`).
- **Malicious-input / DoS protection:** configurable limits on read / `.ab` archive / carving / Tika
  sizes, decompression-bomb protection on ZIP and images, SQLite carver header validation and
  depth/cycle limits in dfVFS.

Details in [`docs/SECURITY.md`](docs/SECURITY.md).

---

## 9. Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — engine architecture, pipeline phases and the five
  usage modes.
- [`docs/FORMATS.md`](docs/FORMATS.md) — supported evidence formats and the data/metadata extracted
  from each (**what it does**).
- [`docs/LIMITATIONS.md`](docs/LIMITATIONS.md) — known limits, caveats and non-goals (**what it does
  not do**).
- [`docs/ENCRYPTION.md`](docs/ENCRYPTION.md) — what can be unlocked (with keys) and what cannot.
- [`docs/LIBRARIES.md`](docs/LIBRARIES.md) — libraries, external tools and their licenses.
- [`docs/SECURITY.md`](docs/SECURITY.md) — read-only guarantees, isolation and input hardening.

---

## 10. License

This project is released under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)** —
see the [`LICENSE`](LICENSE) file.

It relies on third-party forensic libraries under their own licenses (MIT, Apache-2.0, LGPL and, for
some external tools, GPL). Components that are permissively or weakly-copyleft licensed
(MIT/Apache/LGPL) are linked/imported directly; strong-copyleft tools (GPL/AGPL, e.g. Plaso,
`sleuthkit`/`foremost` CLIs) are invoked **only as external processes**. See
[`docs/LIBRARIES.md`](docs/LIBRARIES.md) for the per-component breakdown and
[`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) for the full third-party notices.
