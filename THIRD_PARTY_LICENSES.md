# Third-party notices and licenses

**afef_metadati** is licensed under **GPL-3.0-or-later** (see [`LICENSE`](LICENSE)). It builds on
third-party components that remain governed by **their own** licenses. This file lists those
components and how they are used; it does not relicense any of them.

## Integration model (why this is license-clean)

- **Permissive / weak copyleft** components (MIT, Apache-2.0, BSD, LGPL) are imported/linked
  **directly** into the Python process.
- **Strong copyleft** tools (GPL/AGPL) are invoked **only as external processes** (separate
  executables communicating via pipes/sockets), never linked into the codebase. Under the FSF's
  "aggregation / arm's-length process" interpretation, this keeps their licenses from extending to
  this project's code, and vice versa.
- **No third-party binaries or model weights are redistributed in this repository.** System tools
  are installed from upstream at Docker build time (the repo ships only the `Dockerfile` recipe);
  Python/Node dependencies are fetched by `pip`/`npm`; AI model weights are served by a separate
  runtime (Ollama) and are never bundled here.

> Each component is distributed with its own full license text by its own project. The notes below
> state the commonly published license of each component; consult the upstream project for the
> authoritative terms. Pinned versions are in [`pyproject.toml`](pyproject.toml),
> [`requirements.txt`](requirements.txt) and [`webui/package.json`](webui/package.json).

---

## Python libraries (imported directly)

### Disk images, volumes and filesystems

| Component | License |
|---|---|
| `libewf-python` (pyewf) | LGPL-3.0-or-later |
| `libvmdk-python`, `libvhdi-python`, `libqcow-python` | LGPL-3.0-or-later |
| `libvsgpt-python`, `libvslvm-python`, `libvshadow-python` | LGPL-3.0-or-later |
| `libbde-python`, `libluksde-python`, `libfvde-python` | LGPL-3.0-or-later |
| `libfsntfs-python` | LGPL-3.0-or-later |
| `pytsk3` (The Sleuth Kit bindings) | TSK core: IBM Public License 1.0 / Common Public License 1.0 |
| `dfvfs` | Apache-2.0 |

### Artifacts, email and application data

| Component | License |
|---|---|
| `libpff-python` (PST/OST) | LGPL-3.0-or-later |
| `libevt-python`, `libevtx-python` | LGPL-3.0-or-later |
| `libscca-python`, `liblnk-python`, `libfwsi-python`, `libesedb-python` | LGPL-3.0-or-later |
| `regipy` | MIT |
| `olefile` | BSD-2-Clause |

### Text, media and crypto

| Component | License |
|---|---|
| `pypdf` | BSD-3-Clause |
| `charset-normalizer` | MIT |
| `Pillow` | MIT-CMU / HPND |
| `pi-heif` | Apache-2.0 / BSD (bundled libheif: LGPL) |
| `imagehash` | BSD-2-Clause |
| `pytesseract` | Apache-2.0 |
| `pycryptodome` | BSD-2-Clause + Public Domain (Unlicense) |
| `iphone-backup-decrypt` | MIT |
| `python-magic` | MIT |
| `fonttools` | MIT |
| `tika` (Python client) | Apache-2.0 |

### Service, SDK and UI

| Component | License |
|---|---|
| `fastapi` | MIT |
| `uvicorn` | BSD-3-Clause |
| `pydantic` | MIT |
| `requests` | Apache-2.0 |
| `nicegui` (legacy UI) | MIT |
| `pywebview`, `qtpy` (optional desktop extras) | BSD-3-Clause / MIT |
| `PyQt6`, `PyQt6-WebEngine` (optional desktop extras) | GPL-3.0 **or** commercial (Riverbank) — optional, not installed by default |

> **Note on the optional Qt desktop extras.** `PyQt6` is dual-licensed GPL-3.0 / commercial. It is an
> **optional** dependency (`requirements-desktop.txt`), used only for the native desktop window of the
> legacy NiceGUI UI. Since this project is itself GPL-3.0-or-later, PyQt6's GPL option is compatible;
> if you do not install the desktop extras, it is not present at all.

---

## External tools (invoked as separate processes — not linked, not bundled in the repo)

| Tool | Purpose | License |
|---|---|---|
| Apache **Tika** | Office / OLE2 / embedded-object text (Java server) | Apache-2.0 |
| **Tesseract** | OCR engine (default) | Apache-2.0 |
| **`cryptsetup`** | LUKS2 volumes | GPL-2.0-or-later |
| The Sleuth Kit CLI (`blkls`, `fls`, `icat`) | filesystem/carving helpers | IBM/Common Public License + GPL |
| **`foremost`** | file carving | Public Domain |
| **Plaso** (`log2timeline`, `psort`) | super-timeline | Apache-2.0 |
| **Ollama** | local model runtime (HTTP) | MIT |
| **Docker** | optional runner for the Plaso image | Apache-2.0 (Engine) |

---

## Frontend — Web SPA (`webui/`, fetched by npm, not bundled in the repo)

| Component | License |
|---|---|
| `vue`, `vue-router`, `pinia` | MIT |
| `quasar`, `@quasar/vite-plugin`, `@vitejs/plugin-vue` | MIT |
| `@quasar/extras` | MIT (bundled icon fonts/CSS under OFL-1.1 / Apache-2.0 / MIT) |
| `axios` | MIT |
| `vite`, `vitest`, `@vue/test-utils`, `jsdom`, `sass-embedded` (dev) | MIT |

---

## AI models (optional, opt-in — served via Ollama, not bundled)

The optional vision-model captioning (off by default, `usa_vlm=False`) and any future LLM used for
downstream indexing/retrieval run **as inference** through a separate Ollama runtime. Model **weights
are never included in this repository**.

Each model carries **its own license / acceptable-use policy** (e.g. the default `qwen2.5vl:7b` and
other "open-weights" models may be under Apache-2.0 or under custom community licenses that are free
to use but **not** OSI-approved open source). Those terms govern **your use of the model**, not this
project's source code, and create no obligation on this GPL-3.0 codebase because the models are
neither linked nor redistributed here. Review the license of whichever model tag you choose to pull.
