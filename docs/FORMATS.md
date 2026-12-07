# Supported formats and extractable data

This document describes **what the pipeline can open** and **what it extracts** from each kind of
evidence. For what it cannot (yet) do, see [`LIMITATIONS.md`](LIMITATIONS.md); for encrypted
evidence, see [`ENCRYPTION.md`](ENCRYPTION.md).

Formats are recognized **by signature**, not by file extension.

## Evidence containers

### Desktop / disk images

| Format | Opened with | Notes |
|---|---|---|
| **EWF / E01** (Expert Witness) | `libewf` (pyewf) | Acquisition hashes verified against the EWF header. |
| **raw / dd** (incl. split) | `pytsk3` / `dfVFS` | Plain sector images. |
| **VHD / VHDX** | `libvhdi` (pyvhdi) | Fixed images. |
| **VMDK** | `libvmdk` (pyvmdk) | |
| **QCOW2** | `libqcow` (pyqcow) | |
| **GPT / MBR partition tables** | `libvsgpt` / `dfVFS` | All partitions are enumerated. |
| **LVM** | `libvslvm` / `dfVFS` | Logical volumes. |
| **VSS** (Volume Shadow Copies) | `libvshadow` | Historical snapshots. |

Filesystems inside those containers are walked through `pytsk3` / `dfVFS` (NTFS, FAT, ext, HFS+,
APFS, XFS …), producing the file/folder tree including deleted entries where the filesystem exposes
them.

### Encrypted volumes (keys/passwords assumed provided)

| Format | Opened with |
|---|---|
| **BitLocker** | `libbde` (pybde) |
| **LUKS1** | `libluksde` (pyluksde) |
| **LUKS2** | `cryptsetup` (external) |
| **FileVault / APFS (encrypted)** | `libfvde` / `dfVFS` |

### Mobile

| Format | Opened with | Notes |
|---|---|---|
| **iOS backup (iTunes, plaintext)** | shared `Manifest` logic | Resolves the `Manifest.db` file map. |
| **iOS backup (iTunes, encrypted)** | `iphone_backup_decrypt` (MIT) | Decrypted with the backup password. |
| **Android `.ab` backup** | re-implemented (`pycryptodome`) | Supports the encrypted `.ab` format. |
| **Full-filesystem extraction (FFS)** | archive readers (zip/tar) | iLEAPP/ALEAPP-style extractions. |
| **Cellebrite UFDR** | dedicated reader | Report + embedded files. |

### Email and loose files

| Format | Opened with | Notes |
|---|---|---|
| **PST / OST** (Outlook) | `libpff` (pypff) | Folder tree + messages + attachment counts. |
| **Mixed folders / loose files** (`fs_dir`) | native | Any heterogeneous folder of files. |

## Extracted data and metadata

| Category | What is extracted | Tools |
|---|---|---|
| **File/folder tree** | Full inventory of entries (incl. deleted where available), sizes, timestamps, paths. | adapters |
| **Document text** | Text from PDF and plaintext; Office / OLE2 / OOXML / RTF / embedded objects via Tika. | `pypdf`, `charset-normalizer`, Apache Tika |
| **Image metadata** | EXIF, **GPS** coordinates, perceptual hash (pHash), optional **OCR** and optional **vision-model** captions; HEIC support. | `Pillow`, `imagehash`, `pytesseract`, `pi_heif`, Ollama VLM |
| **Application databases** | Messages, calls, locations, app usage, health data, contacts from iOS/macOS/Android/Windows app SQLite databases. | app-DB parsers |
| **Messaging** | WhatsApp (iOS `ChatStorage.sqlite`, Android `msgstore.db`), Telegram (Android `cache4.db`; Telegram Desktop `tdata`, decrypted offline — media/account/settings, no chat text). | app-DB parsers, Telegram Desktop extractor |
| **iOS notes** | Notes from `NoteStore.sqlite` (unprotected notes). | app-DB parser |
| **Windows artifacts** | Registry, Event Log (EVT/EVTX), Prefetch, LNK shortcuts, Amcache, SRUM, JumpLists, ShellBags, Recycle Bin, browser history. | `regipy`, `pyevt`/`pyevtx`, `pyscca`, `pylnk`, `pyfwsi`, `pyesedb`, `olefile` |
| **Email messages** | Sender, recipients (from RFC822 headers), subject, date, body preview, attachment count. | `pypff` + stdlib `email` |
| **Deleted records** | Records recovered from SQLite free-list / unallocated pages. | SQLite carver |
| **File carving** | Files reconstructed from unallocated space. | `foremost` / `blkls` (external) |
| **Timeline** | Super-timeline generation. | **Plaso** (external process) |

Each extracted item becomes a typed **record** in the case SQLite database and is indexed with FTS5,
so it is searchable and filterable, and included in the JSONL export.
