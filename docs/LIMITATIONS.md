# Known limitations and non-goals

An honest list of what the pipeline **does not** do, either by design (scope) or because it is not
yet implemented. For the positive capabilities, see [`FORMATS.md`](FORMATS.md).

## Scope (by design)

- **No acquisition.** Images, backups and extractions are assumed to already exist; the project does
  not image devices.
- **No key recovery / no breaking of encryption.** Keys and passwords are assumed to be provided
  (see [`ENCRYPTION.md`](ENCRYPTION.md)).
- **Prototype-grade.** This is research / prototype software, not a certified forensic suite:
  validate results against trusted tools before relying on them in casework.

## Encryption caveats

- **LUKS2** requires the system `cryptsetup` binary (available in the Docker image; install it for
  bare-metal runs).
- **iOS protected notes** cannot be decrypted (the key lives in the device keychain).
- **WhatsApp `.crypt14`/`.crypt15`** backup files are not decrypted; the parser needs the decrypted
  `msgstore.db` from a full-filesystem extraction.
- **SQLCipher** application databases (e.g. some Threema builds) are not opened even when a candidate
  key is recovered.
- Deriving a **DPAPI** master key from a user password is not validated.

## Data-coverage caveats

- **Carving** (file and deleted-record recovery) runs on real block devices / images; it is not
  applied across virtual or still-encrypted layers.
- Several **application databases are only available from full-filesystem (FFS) extractions**, not
  from standard backups — e.g. Telegram Android (`cache4.db`) and various iOS stores
  (`routined`/location, `knowledgeC`, Health).
- **Telegram Desktop** yields account/settings/media but **no chat text** (not stored locally);
  **Telegram iOS** (postbox format) is not parsed.
- **WhatsApp**: call logs are not parsed; there is no WhatsApp Desktop/macOS message parser.
- **Unrecognized file types** fall back to a MIME-level classification without deep content
  extraction.

## Formats not (yet) handled

- **AFF4**, EnCase logical evidence (**L01/Lx01/Ex01**), **VDI**, dynamic **VHD**, some segmented raw
  layouts.
- Some **Android physical** extraction layouts.

## Performance and environment

- **OCR** and **vision-model** captioning are computationally expensive and off by default; enable
  them deliberately.
- Time estimates are intentionally **conservative** (reported durations are meant to be ≥ the real
  time, never optimistic).
- **Plaso** is not bundled in the Docker image (it would require Docker-in-Docker); install it in a
  separate virtualenv and point the pipeline at its executables.
