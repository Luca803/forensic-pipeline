'''
A11 inc.3 - Apertura di un backup Android .ab, in un modulo IMPORT-SAFE (nessun main).
La usano sia il lettore (backup_android.py) sia la pipeline di estrazione (per ri-decodificare
il .ab e leggerne i byte via sorgente_byte).

Formato .ab: intestazione di testo + payload = (AES-CBC se cifrato) -> (zlib se compresso) -> TAR.
Catena di decifratura: password -PBKDF2-> chiave utente -AES-> [IV+master key+checksum]
                       master key -AES-> payload -zlib-> TAR.
'''
import hmac
import os
import sys
import tarfile
import zlib

from Crypto.Cipher import AES
from Crypto.Hash import SHA1
from Crypto.Protocol.KDF import PBKDF2

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import FileSizeLimitError, SecureTempDir

MAX_PBKDF2_ITERS = 1_000_000
MAX_AB_DECOMPRESSED_BYTES = int(os.environ.get("APP_MAX_AB_BYTES", 2 * 1024**3))


def leggi_righe(dati, n):
    """Legge le prime n righe di testo (terminate da \\n) e restituisce (righe, offset_del_resto).
    Serve perché il payload binario contiene \\n: non si può fare split() su tutto il file."""
    righe, pos = [], 0
    for _ in range(n):
        fine = dati.index(b"\n", pos)
        righe.append(dati[pos:fine])
        pos = fine + 1
    return righe, pos


def _leggi_righe_stream(f, n, max_line=4096):
    """Legge esattamente `n` righe terminate da \\n da uno stream binario."""
    righe = []
    for _ in range(n):
        riga = f.readline(max_line + 1)
        if not riga.endswith(b"\n"):
            raise ValueError("intestazione .ab troncata o riga troppo lunga")
        righe.append(riga[:-1])
    return righe


class PasswordErrata(Exception):
    """La password non apre il backup (la master key decifrata non ha una struttura valida)."""


def _campo_lunghezza(buffer, p):
    """
    Legge un campo con prefisso di lunghezza di 1 byte: [len][dati]. Restituisce (dati, nuova_pos).
    Con la password sbagliata il blob è spazzatura: le lunghezze sfociano fuori dal buffer, e lo rileviamo.
    """
    if p >= len(buffer):
        raise PasswordErrata("password errata: struttura della master key non valida")
    n = buffer[p]
    if n == 0 or p + 1 + n > len(buffer):
        raise PasswordErrata("password errata: struttura della master key non valida")
    return buffer[p + 1:p + 1 + n], p + 1 + n


def _unpad_pkcs7(data, block_size=16):
    """Rimuove e valida rigorosamente il padding PKCS#7 (evita troncamenti con pad=0 o pad>16)."""
    if not data or len(data) % block_size != 0:
        raise PasswordErrata("dato cifrato non allineato al blocco AES")
    pad = data[-1]
    if pad < 1 or pad > block_size or data[-pad:] != bytes([pad]) * pad:
        raise PasswordErrata("padding PKCS#7 non valido (password errata o dato corrotto)")
    return data[:-pad]


def _android_key_variants(master_key):
    """Varianti storiche della codifica Java char->UTF-8 usata da Android per il checksum PBKDF2."""
    # Android >= 4.4: byte unsigned (0..255) -> char -> UTF-8
    yield "".join(chr(b) for b in master_key).encode("utf-8")
    # Android < 4.4: byte signed (-128..127 -> 0xFF80..0xFFFF) -> char -> UTF-8
    yield "".join(chr(b if b < 128 else 0xFF00 + b) for b in master_key).encode("utf-8")
    # Byte grezzi della master key (implementazioni custom)
    yield master_key


def _decifra_master_key(intestazione, password):
    """Ricostruisce e valida (iv_master, master_key) dal blob dell'intestazione .ab."""
    salt_pw = bytes.fromhex(intestazione["salt_password"])
    salt_cs = bytes.fromhex(intestazione["salt_checksum"])
    iv_utente = bytes.fromhex(intestazione["iv_utente"])
    blob = bytes.fromhex(intestazione["blob_master_key"])
    iterazioni = int(intestazione["iterazioni"])
    if iterazioni <= 0 or iterazioni > MAX_PBKDF2_ITERS:
        raise ValueError(f"numero di iterazioni PBKDF2 fuori limite: {iterazioni}")
    if len(iv_utente) != 16 or len(blob) == 0 or len(blob) % 16 != 0:
        raise ValueError("intestazione crittografica .ab non valida")

    chiave_utente = PBKDF2(password.encode("utf-8"), salt_pw, dkLen=32, count=iterazioni, hmac_hash_module=SHA1)
    blob_chiaro = _unpad_pkcs7(AES.new(chiave_utente, AES.MODE_CBC, iv_utente).decrypt(blob), 16)
    iv_master, p = _campo_lunghezza(blob_chiaro, 0)
    master_key, p = _campo_lunghezza(blob_chiaro, p)
    checksum, p = _campo_lunghezza(blob_chiaro, p)
    if len(iv_master) != 16 or len(master_key) not in (16, 24, 32) or p != len(blob_chiaro):
        raise PasswordErrata("password errata: IV, master key o struttura checksum non validi")

    valido = any(
        hmac.compare_digest(
            PBKDF2(cand, salt_cs, dkLen=len(checksum), count=iterazioni, hmac_hash_module=SHA1),
            checksum,
        )
        for cand in _android_key_variants(master_key)
    )
    if not valido:
        raise PasswordErrata("password errata: checksum della master key non valido")
    return iv_master, master_key


def decifra_payload(payload, intestazione, password):
    """Ricostruisce la master key dalla password e decifra il payload (AES-256-CBC)."""
    iv_master, master_key = _decifra_master_key(intestazione, password)
    if not payload or len(payload) % 16 != 0:
        raise PasswordErrata("payload .ab cifrato non valido o troncato")
    chiaro = AES.new(master_key, AES.MODE_CBC, iv_master).decrypt(payload)
    return _unpad_pkcs7(chiaro, 16)


def _scrivi_decompresso(out_f, data, decomp, total_out, max_out):
    if decomp is None:
        total_out += len(data)
        if max_out > 0 and total_out > max_out:
            raise FileSizeLimitError(f"backup .ab oltre il limite di {max_out} byte")
        out_f.write(data)
        return total_out

    if max_out > 0:
        remaining = max_out - total_out
        dec = decomp.decompress(data, max_length=remaining + 1)
        total_out += len(dec)
        if total_out > max_out or decomp.unconsumed_tail:
            raise FileSizeLimitError(f"backup .ab decompresso oltre il limite di {max_out} byte")
    else:
        dec = decomp.decompress(data)
        total_out += len(dec)
    if dec:
        out_f.write(dec)
    return total_out


def apri_ab(percorso, password=None, max_bytes=None):
    """Apre un .ab in streaming (decifratura + decompressione limitata su temp 0700) e
    restituisce (metadati_intestazione, oggetto tarfile)."""
    max_out = MAX_AB_DECOMPRESSED_BYTES if max_bytes is None else int(max_bytes)
    tmp = SecureTempDir(prefix="ab_")
    try:
        tar_path = os.path.join(tmp.path, "backup.tar")
        with open(percorso, "rb") as f:
            base = _leggi_righe_stream(f, 4)
            meta = {
                "magic": base[0].decode("ascii", "replace"),
                "versione": base[1].decode("ascii", "replace"),
                "compresso": base[2] == b"1",
                "cifratura": base[3].decode("ascii", "replace"),
            }
            if meta["magic"] != "ANDROID BACKUP":
                raise ValueError("non è un file Android Backup (.ab)")

            if meta["cifratura"] == "none":
                cipher = None
            elif meta["cifratura"] == "AES-256":
                if not password:
                    raise ValueError("backup cifrato: serve la password")
                crypto = _leggi_righe_stream(f, 5)
                meta.update(
                    salt_password=crypto[0].decode("ascii"),
                    salt_checksum=crypto[1].decode("ascii"),
                    iterazioni=crypto[2].decode("ascii"),
                    iv_utente=crypto[3].decode("ascii"),
                    blob_master_key=crypto[4].decode("ascii"),
                )
                iv_master, master_key = _decifra_master_key(meta, password)
                cipher = AES.new(master_key, AES.MODE_CBC, iv_master)
            else:
                raise ValueError(f"cifratura non gestita: {meta['cifratura']}")

            decomp = zlib.decompressobj() if meta["compresso"] else None
            total_out = 0
            pending_cipher = b""
            prev_plain = b""
            with open(tar_path, "wb") as out_f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    if cipher is not None:
                        data = pending_cipher + chunk
                        rem = len(data) % 16
                        if rem:
                            pending_cipher = data[-rem:]
                            data = data[:-rem]
                        else:
                            pending_cipher = b""
                        if not data:
                            continue
                        plain = cipher.decrypt(data)
                        if prev_plain:
                            to_emit = prev_plain + plain[:-16]
                        else:
                            to_emit = plain[:-16]
                        prev_plain = plain[-16:]
                    else:
                        to_emit = chunk
                    if to_emit:
                        total_out = _scrivi_decompresso(out_f, to_emit, decomp, total_out, max_out)

                if cipher is not None:
                    if pending_cipher or not prev_plain:
                        raise PasswordErrata("payload .ab cifrato non valido o troncato")
                    last_plain = _unpad_pkcs7(prev_plain, 16)
                    if last_plain:
                        total_out = _scrivi_decompresso(out_f, last_plain, decomp, total_out, max_out)
                if decomp is not None:
                    tail = decomp.flush()
                    total_out += len(tail)
                    if max_out > 0 and total_out > max_out:
                        raise FileSizeLimitError(f"backup .ab decompresso oltre il limite di {max_out} byte")
                    if tail:
                        out_f.write(tail)

        tar = tarfile.open(tar_path, "r:")
        orig_close = tar.close

        def _close_and_cleanup():
            try:
                orig_close()
            finally:
                tmp.cleanup()

        tar.close = _close_and_cleanup
        return meta, tar
    except Exception:
        tmp.cleanup()
        raise
