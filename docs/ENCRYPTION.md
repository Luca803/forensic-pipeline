# Encryption coverage

The project **does not break encryption**. It assumes that the relevant keys or passwords are
**provided** (this is the stated scope: acquisition and key recovery are out of scope). Given the
correct secret, it can open the evidence; without it, the data stays closed.

Passwords/keys are supplied per evidence through the pipeline configuration (e.g. `PipelineConfig.
passwords` in the SDK, `--password` on the CLI, or the corresponding UI/API field). A password can be
keyed by evidence id, path, basename, or a wildcard.

## What can be unlocked (with the correct key/password)

| Evidence | Mechanism |
|---|---|
| **BitLocker** volumes | `libbde` (pybde) |
| **LUKS1** volumes | `libluksde` (pyluksde) |
| **LUKS2** volumes | `cryptsetup` (external process) |
| **FileVault / encrypted APFS** | `libfvde` / dfVFS |
| **Encrypted iOS (iTunes) backups** | `iphone_backup_decrypt` (MIT) using the backup password |
| **Encrypted Android `.ab` backups** | re-implemented AES decryption (`pycryptodome`) |

## What cannot be recovered

| Data | Why |
|---|---|
| **iOS protected notes** | Decryption requires a key stored in the device keychain, which is not available from a backup/extraction alone. |
| **WhatsApp `.crypt14` / `.crypt15` backups** | The parser works on the **decrypted** `msgstore.db` (as found in a full-filesystem extraction of the app sandbox); the encrypted `/sdcard` backup file is not decrypted here. |
| **Telegram Desktop chat text** | Telegram Desktop does not keep message text locally in readable form; the `tdata` profile is decrypted offline (account, settings, media) but there is no chat text to recover. |
| **SQLCipher-encrypted app databases** (e.g. some Threema builds) | Even when a candidate key is recovered, opening the database requires matching the exact SQLCipher parameters of that build. |

## A note on DPAPI

Windows DPAPI blobs can be decrypted when the required master key material is available (validated
against known-answer tests). Deriving a DPAPI master key **from a user password** is not validated
and is treated as out of scope.

See [`LIMITATIONS.md`](LIMITATIONS.md) for the broader list of caveats.
