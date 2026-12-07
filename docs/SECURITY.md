# Security and forensic integrity

The pipeline is designed to be safe to point at real evidence and to run as a local service.

## Read-only guarantees on evidence

- **No writes to evidence.** Adapters open evidence read-only.
- **SQLite evidence** is opened with `mode=ro&immutable=1`, so SQLite performs no WAL checkpoint and
  creates no `-wal` / `-shm` side files next to the evidence.
- **Docker** mounts `test_data/` (and any evidence root) as read-only (`:ro`), and the container runs
  as a non-root user (`forense`).

## Service isolation

- The NiceGUI UI and the FastAPI server bind to **`127.0.0.1`** by default.
- The REST API is **fail-closed**: without a configured `TIR_TES_API_KEY`, protected endpoints
  return `401` (unless explicitly started with `--allow-unauthenticated` for local development).
- API keys are checked with **constant-time** comparison (Bearer token or `X-API-Key`).
- In the SPA deployment only the `webui` container is published; it reverse-proxies the API on the
  same origin, so no cross-origin exposure is needed.

## Path and input protection

- File picker and API paths are guarded against **path traversal** using an allow-list of input
  roots (`allowed_input_roots`), identifier regexes and `commonpath` checks.
- Symlinks that escape a mounted evidence root are rejected by the security jail.

## Denial-of-service / malicious-input hardening

- Configurable size limits on file reads, `.ab` archives, carving and Tika streams
  (`APP_MAX_FILE_BYTES`, `APP_MAX_AB_BYTES`, `APP_MAX_IMAGE_PIXELS`, `APP_TIKA_WRITE_LIMIT`,
  `CARVING_MAX_UNALLOC_BYTES`).
- **Decompression-bomb** protection on ZIP archives and images.
- SQLite carver validates database headers before parsing.
- `dfVFS` traversal enforces depth and cycle limits.

## Scope and disclaimer

Acquisition of evidence and recovery of encryption keys are **out of scope** (keys/passwords are
assumed provided). This is research / prototype-grade software: validate its output against trusted
tools before relying on it for casework. See [`LIMITATIONS.md`](LIMITATIONS.md).
