# Libraries, external tools and licenses

> For the formal third-party notices (every component and its license), see
> [`../THIRD_PARTY_LICENSES.md`](../THIRD_PARTY_LICENSES.md).

## Licensing policy

`afef_metadati` itself is **GPL-3.0-or-later**. Its dependencies are composed so that licenses stay
compatible:

- **Permissive / weak copyleft** (MIT, Apache-2.0, BSD, LGPL) components are imported/linked
  **directly** in the Python process.
- **Strong copyleft** tools (GPL/AGPL) are invoked **only as external processes** (separate
  executables), never linked into the codebase.

Each dependency remains governed by **its own** license; the notes below reflect the integration
model and the commonly published license of each component — always consult the package itself for
authoritative terms. The pinned versions live in [`pyproject.toml`](../pyproject.toml) and
[`requirements.txt`](../requirements.txt).

## Python libraries (imported directly)

### Disk images, volumes and filesystems

| Library | Role | License |
|---|---|---|
| `libewf` (pyewf) | EWF / E01 images | LGPL-3.0 |
| `libvmdk`, `libvhdi`, `libqcow` | VMDK / VHD(X) / QCOW2 | LGPL-3.0 |
| `libvsgpt`, `libvslvm`, `libvshadow` | GPT partitions / LVM / Shadow Copies | LGPL-3.0 |
| `libbde`, `libluksde`, `libfvde` | BitLocker / LUKS1 / FileVault | LGPL-3.0 |
| `libfsntfs` | NTFS | LGPL-3.0 |
| `pytsk3` | The Sleuth Kit bindings (walk filesystems) | TSK core: IBM/Common Public License |
| `dfvfs` | Virtual filesystem stack (containers, volumes, crypto) | Apache-2.0 |

### Artifacts, email and application data

| Library | Role | License |
|---|---|---|
| `pypff` | PST / OST email | LGPL-3.0 |
| `pyevt`, `pyevtx` | Windows Event Log | LGPL-3.0 |
| `pyscca`, `pylnk`, `pyfwsi`, `pyesedb` | Prefetch / LNK / ShellBags / ESE (SRUM, Amcache) | LGPL-3.0 |
| `regipy` | Windows Registry | MIT |
| `olefile` | OLE2 / JumpLists | BSD |

### Text, media and crypto

| Library | Role | License |
|---|---|---|
| `pypdf` | PDF text | BSD |
| `charset-normalizer` | Text encoding detection | MIT |
| `Pillow`, `pi-heif` | Images, HEIC | MIT-CMU / HPND-style |
| `imagehash` | Perceptual hashing | BSD |
| `pytesseract` | OCR front-end (Tesseract) | Apache-2.0 |
| `pycryptodome` | AES for `.ab` / DPAPI helpers | BSD-2-Clause + public domain |
| `iphone-backup-decrypt` | Encrypted iOS backup decryption | MIT |
| `python-magic` | libmagic bindings (signatures) | MIT |

### Service, SDK and UI

| Library | Role | License |
|---|---|---|
| `fastapi`, `uvicorn`, `pydantic` | REST API | MIT / BSD / MIT |
| `nicegui` | Legacy desktop/web UI | MIT |
| Vue 3, Quasar, Pinia, Vue Router, Axios (`webui/`) | Web SPA | MIT |

## External tools (invoked as separate processes)

| Tool | Role | License | Notes |
|---|---|---|---|
| **Apache Tika** | Office / OLE2 / embedded-object text | Apache-2.0 | Runs as a Java server. |
| **Tesseract** | OCR engine | Apache-2.0 | Called by `pytesseract`. |
| **`cryptsetup`** | LUKS2 volumes | GPL-2.0+ | External process → no linking. |
| **`sleuthkit`** CLI, **`foremost`**, **`blkls`** | file carving | GPL / public domain | External processes. |
| **Plaso** (`log2timeline`/`psort`) | super-timeline | Apache-2.0 | Installed in a **separate** virtualenv (dependency conflicts). |
| Ollama + a vision model | optional image captioning | per model | Optional, off by default. |

> Because GPL tools such as `cryptsetup`, `sleuthkit`/`foremost` and the Plaso CLI are only ever run
> as external executables, they do not affect the licensing of the imported Python codebase.
