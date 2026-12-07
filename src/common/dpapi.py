"""
Decifratura offline di un BLOB DPAPI (Windows `CryptUnprotectData`), dato il master key dell'utente.

Il DPAPI avvolge piccoli segreti (chiavi di app, cookie/credenziali di Chrome/Edge, chiave SQLCipher
di Signal, chiave dei DB di WhatsApp Desktop) con una chiave derivata dal master key dell'utente.
Avendo il master key (64 byte) e il blob si recupera il segreto **offline**, senza Windows.

Reimplementazione pulita (solo PyCryptodome + stdlib, niente codice GPL): l'algoritmo è pubblico
e il decifratore è validato su known-answer test Windows reali (vedi `tests/test_dpapi.py`):
3DES/SHA-1 (legacy) e AES-256/SHA-512 (moderno), con e senza *entropy* (secondo segreto opzionale).

Fuori perimetro (per ora): ricavare il master key dalla PASSWORD dell'utente (file master key +
`PBKDF2`) — algoritmo noto, non ancora validato su un vettore pulito: si aggancia quando c'è un
campione reale. Qui si parte dal master key già disponibile.
"""
import hashlib
import hmac
import os
import struct
import sys

from Crypto.Cipher import AES, DES3

_COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if _COMMON_DIR not in sys.path:
    sys.path.insert(0, _COMMON_DIR)
from forense_io import log_forense

_log = log_forense("dpapi")

# provider DPAPI standard (df9d8cd0-1501-11d1-8c7a-00c04fc297eb), in testa a ogni blob a offset 4
_PROVIDER = bytes.fromhex("d08c9ddf0115d1118c7a00c04fc297eb")

_CIFRA = {0x6603: ("DES3", 24, 8), 0x6610: ("AES", 32, 16)}     # cryptAlgo -> (cifra, keylen, ivlen)
_HASH = {0x8004: ("sha1", 64), 0x8009: ("sha1", 64), 0x800e: ("sha512", 128)}   # hashAlgo -> (hash, blocco)

_u32 = lambda b, o: struct.unpack_from("<I", b, o)[0]


def is_dpapi_blob(data):
    """Vero se `data` inizia come un blob DPAPI (versione 1 + provider GUID standard)."""
    return len(data) >= 20 and data[4:20] == _PROVIDER


def _guid(b):
    """16 byte GUID Windows -> testo 8-4-4-4-12 (primi 3 campi little-endian, ultimi 2 big-endian)."""
    a, c, d = struct.unpack_from("<IHH", b, 0)
    e = b[8:10]
    f = b[10:16]
    return f"{a:08x}-{c:04x}-{d:04x}-{e.hex()}-{f.hex()}"


def blob_master_guid(blob):
    """GUID del master key necessario per questo blob (per sapere quale file master key usare); None se non è un blob."""
    return _guid(blob[24:40]) if (is_dpapi_blob(blob) and len(blob) >= 40) else None


def _session_key(masterkey, nonce, hname, blocco, entropy, verif, win7):
    """Chiave di sessione / firma. Due formule storiche (XP e Win7): il chiamante prova entrambe."""
    mk = hashlib.sha1(masterkey).digest() if len(masterkey) > 20 else masterkey
    if win7:
        h = hmac.new(mk, nonce, hname)
    else:                                                       # XP: HMAC "manuale" con pad modificato
        mk = mk + b"\x00" * blocco
        ipad = bytes(x ^ 0x36 for x in mk[:blocco])
        opad = bytes(x ^ 0x5c for x in mk[:blocco])
        h = hashlib.new(hname, opad + hashlib.new(hname, ipad + nonce).digest())
    if entropy:
        h.update(entropy)
    if verif:
        h.update(verif)
    return h.digest()


def _derive_key(sk, keylen, hname, blocco):
    """Dalla chiave di sessione alla chiave della cifra (schema CryptDeriveKey di Windows)."""
    if len(sk) > blocco:
        sk = hashlib.new(hname, sk).digest()
    if len(sk) >= keylen:
        return sk[:keylen]
    sk = sk + b"\x00" * blocco
    ipad = bytes(x ^ 0x36 for x in sk[:blocco])
    opad = bytes(x ^ 0x5c for x in sk[:blocco])
    return (hashlib.new(hname, ipad).digest() + hashlib.new(hname, opad).digest())[:keylen]


def blob_decrypt(masterkey, blob, entropy=None):
    """Decifra un blob DPAPI col `masterkey` (64 byte). Ritorna il testo in chiaro (bytes) se la firma
    HMAC verifica, altrimenti **None** (master key/entropy sbagliati, o blob non valido): niente output
    silenziosamente errato. `entropy` = secondo segreto opzionale legato al blob."""
    try:
        if not is_dpapi_blob(blob) or len(blob) < 48:
            return None
        desc_len = _u32(blob, 44)
        o = 48 + desc_len
        if o + 12 > len(blob):
            return None
        crypt_algo = _u32(blob, o); o += 8                      # salta cryptAlgoLen
        salt_len = _u32(blob, o); o += 4
        if o + salt_len + 4 > len(blob):
            return None
        salt = blob[o:o + salt_len]; o += salt_len
        hk_len = _u32(blob, o); o += 4 + hk_len                 # hmacKey (di norma vuoto)
        if o + 12 > len(blob):
            return None
        hash_algo = _u32(blob, o); o += 8                       # salta hashAlgoLen
        hm_len = _u32(blob, o); o += 4
        if o + hm_len + 4 > len(blob):
            return None
        nonce_sig = blob[o:o + hm_len]; o += hm_len
        data_len = _u32(blob, o); o += 4
        if o + data_len + 4 > len(blob):
            return None
        data = blob[o:o + data_len]; o += data_len
        sign_start = o
        sign_len = _u32(blob, o); o += 4
        if len(blob) < o + sign_len:
            return None
        sign = blob[o:o + sign_len]
        if crypt_algo not in _CIFRA or hash_algo not in _HASH:
            return None
        signed = blob[20:sign_start]
        aname, keylen, ivlen = _CIFRA[crypt_algo]
        hname, blocco = _HASH[hash_algo]
        for win7 in (False, True):                             # prova la formula XP, poi Win7
            sk = _session_key(masterkey, salt, hname, blocco, entropy, None, win7)
            key = _derive_key(sk, keylen, hname, blocco)
            try:
                cifr = (AES if aname == "AES" else DES3).new(key, 2, b"\x00" * ivlen)  # mode 2 = CBC
                pt = cifr.decrypt(data)
            except ValueError:
                continue
            pad = pt[-1] if pt else 0
            if 0 < pad <= ivlen and pt[-pad:] == bytes([pad]) * pad:
                pt = pt[:-pad]
            atteso = _session_key(masterkey, nonce_sig, hname, blocco, entropy, signed, win7)
            if hmac.compare_digest(atteso, sign):
                return pt
        return None
    except Exception as e:
        _log.debug("blob_decrypt fallito: %s", e)
        return None
