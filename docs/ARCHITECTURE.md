# Architecture

`afef_metadati` is built around a single shared engine ([`src/app/motore/`](../src/app/motore/)).
Every usage mode (SPA, NiceGUI UI, SDK, REST API, CLI) drives the same engine; the readers are never
duplicated.

## Design principles

- **Read-only on evidence.** The engine never writes to the evidence. SQLite evidence is opened in
  `mode=ro&immutable=1` so no WAL checkpoint or `-shm`/`-wal` side files are created.
- **Recognition by signature, not by extension.** File types are identified from their magic bytes /
  structure, so a renamed or extension-less file is still classified correctly.
- **Per-item error isolation.** A single unreadable file, corrupt record or failing extractor does
  not abort the run; the problem is recorded and the pipeline continues.
- **License-clean composition.** Permissive / weak-copyleft libraries (MIT/Apache/LGPL) are imported
  directly; strong-copyleft tools (GPL/AGPL) are invoked only as external processes. See
  [`LIBRARIES.md`](LIBRARIES.md).

## Processing stages

The engine follows a conceptual path from a raw image/backup to useful, indexable data. Internally
the pipeline runs as checkpointed phases that are **pausable and resumable** (job state is persisted
in the case SQLite database):

```
DISCOVERY  ->  INVENTORY  ->  EXTRACTION  ->  [EXPORT]  ->  [DELETED]  ->  DONE
```

1. **Discovery** — walk the input (file, image, backup, archive or mixed folder), recognize each
   evidence by signature and register it in the case.
2. **Inventory** — for each evidence, an **adapter** opens it read-only and enumerates its contents
   as inventory entries (the file/folder *tree*), including deleted entries where the filesystem
   exposes them.
3. **Extraction** — **extractors** turn inventory entries into **records**: document text, media
   metadata, application-database rows, Windows artifacts, email messages, etc.
4. **Export** (optional) — produce a reproducible dataset (JSONL + Markdown) with a SHA-256 manifest.
5. **Deleted recovery** — recover deleted records from SQLite databases (free-list / unallocated page
   carving) and carve files from unallocated space, prioritising items that still have content.

## Component model

| Layer | Responsibility |
|---|---|
| **Recognition** | Identify evidence and file types by signature. |
| **Adapters** | Open a given evidence type read-only and produce the inventory (tree of entries). One adapter per evidence family (disk image, iOS/Android backup, FFS extraction, UFDR, PST, mixed folder…). |
| **Extractors** | Consume inventory entries and emit typed records (text, media, app DB, artifact, email, carved…). |
| **Storage** | A per-case **SQLite** database with an **FTS5** full-text index over records, plus a persistent `jobs` table with checkpoints. |
| **Export** | Serialize the case to JSONL + Markdown with SHA-256 hashing for integrity and downstream indexing. |

This separation is what makes the project extensible: supporting a new evidence format means adding
an adapter, and extracting a new kind of data means adding an extractor — without touching the rest
of the pipeline.

## Storage and export

- **`caso.sqlite`** holds evidence, the inventory of entries, the extracted records, the FTS5 search
  index and the `jobs` table (with `pause`/`stop`/`resume` checkpoints).
- **Export** produces `documenti.jsonl` (one record per line), `albero.md` (the human-readable tree)
  and `manifest.json` (SHA-256 of every exported file). The JSONL export is the intended hand-off to
  a downstream indexing / retrieval layer.

## Usage modes

See the [README](../README.md#2-usage-modes). The web SPA talks **only** to the REST API; the SDK,
CLI and REST API all call the engine directly; the NiceGUI UI is kept as a legacy interface.
