"""
Decifratura e parsing OFFLINE di un profilo Telegram Desktop (`tdata`).

Telegram Desktop NON tiene un database locale dei messaggi (le chat cloud stanno sui server): da
`tdata`, offline, si recuperano identita`/account, impostazioni, media in cache, bozze e cache
contatti/dialoghi — non il testo delle conversazioni. Modulo PURO (nessuno stato dell'app): la
lettura dei file del `tdata` passa da un `leggi_file` iniettabile, cosi` e` testabile senza
filesystem. Riusa PyCryptodome (gia` dipendenza) + stdlib; AES-IGE implementato su AES-ECB.
"""
import hashlib
import io
import re
import struct

from Crypto.Cipher import AES

_MAGIC_TDF = b"TDF$"
_SOGLIA_KDF_MODERNA = 2001014   # < soglia: KDF legacy (SHA1); >=: KDF moderno (SHA512)

# blocchi DBI_* nel flusso serializzato di tdesktop (block_id int32 big-endian)
_DBI_USER = 0x01        # user_id (int32) + dc_id (uint32)
_DBI_AUTO_LOCK = 0x22   # int32
_RE_ACCOUNT = re.compile(r"^[0-9A-Fa-f]{16}s$")   # file dati di un account: <16 hex>s
_MAGIC_TDEF = b"TDEF"   # contenitore della cache media (AES-256-CTR)


def leggi_tdf(blob):
    """Legge un contenitore TDF: ``TDF$`` + versione (uint32 LE) + dati + md5 (16 byte).

    Ritorna ``{"version": int, "data": bytes, "md5_valid": True}``.
    Solleva ``ValueError`` se il buffer e` troppo piccolo, il magic non e` ``TDF$``,
    o il trailer md5 non combacia con ``md5(dati + len(dati)[LE] + versione[LE] + "TDF$")``.
    """
    if len(blob) < 24:
        raise ValueError("file TDF troppo piccolo")
    if blob[:4] != _MAGIC_TDF:
        raise ValueError("magic TDF non valido")
    version = struct.unpack("<I", blob[4:8])[0]
    data = blob[8:-16]
    md5_atteso = blob[-16:]
    md5 = hashlib.md5(
        data + len(data).to_bytes(4, "little") + struct.pack("<I", version) + _MAGIC_TDF
    ).digest()
    if md5 != md5_atteso:
        raise ValueError("md5 TDF non combacia")
    return {"version": version, "data": data, "md5_valid": True}


def deriva_chiave_locale(passcode, salt, version):
    """Deriva la chiave-passcode (136 byte) che sblocca ``key_datas``.

    Moderno (``version >= _SOGLIA_KDF_MODERNA``): ``SHA512(salt + passcode + salt)`` come input a
    ``PBKDF2-HMAC-SHA512`` (iterazioni 1 senza passcode, 100000 con passcode).
    Legacy: ``PBKDF2-HMAC-SHA1`` del passcode (iterazioni 4 senza passcode, 4000 con).
    """
    pw = passcode.encode("utf-8")
    if version < _SOGLIA_KDF_MODERNA:
        iters = 4000 if passcode else 4
        return hashlib.pbkdf2_hmac("sha1", pw, salt, iters, 136)
    if not passcode:
        prehash = hashlib.sha512(salt + salt).digest()
        return hashlib.pbkdf2_hmac("sha512", prehash, salt, 1, 136)
    prehash = hashlib.sha512(salt + pw + salt).digest()
    return hashlib.pbkdf2_hmac("sha512", prehash, salt, 100000, 136)


def _ige(data, key, iv, cifra):
    """AES-256-IGE su AES-ECB (PyCryptodome). `data` multiplo di 16; `iv` di 32 byte."""
    ecb = AES.new(key, AES.MODE_ECB)
    iv1, iv2 = iv[:16], iv[16:32]
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        if cifra:
            c = ecb.encrypt(bytes(a ^ b for a, b in zip(blk, iv1)))
            c = bytes(a ^ b for a, b in zip(c, iv2))
            out += c
            iv1, iv2 = c, blk
        else:
            p = ecb.decrypt(bytes(a ^ b for a, b in zip(blk, iv2)))
            p = bytes(a ^ b for a, b in zip(p, iv1))
            out += p
            iv1, iv2 = blk, p
    return bytes(out)


def _ige256_encrypt(data, key, iv):
    return _ige(data, key, iv, True)


def _ige256_decrypt(data, key, iv):
    return _ige(data, key, iv, False)


def _prepara_aes_oldmtp(auth_key, msg_key):
    """KDF MTProto v1 ("oldmtp", x=8): deriva (aes_key 32B, aes_iv 32B) da auth_key + msg_key."""
    msg_key = msg_key[:16]
    x = 8
    a = hashlib.sha1(msg_key + auth_key[x:x + 32]).digest()
    b = hashlib.sha1(auth_key[x + 32:x + 48] + msg_key + auth_key[x + 48:x + 64]).digest()
    c = hashlib.sha1(auth_key[x + 64:x + 96] + msg_key).digest()
    d = hashlib.sha1(msg_key + auth_key[x + 96:x + 128]).digest()
    aes_key = a[0:8] + b[8:20] + c[4:16]
    aes_iv = a[8:20] + b[0:8] + c[16:20] + d[0:8]
    return aes_key, aes_iv


def decritta_tdf(encrypted, local_key):
    """Decifra un blob TDF cifrato: ``msg_key(16) || ciphertext``. Verifica ``sha1(pt)[:16] == msg_key``
    (rileva chiave/passcode errati) e srotola il prefisso di lunghezza (uint32 LE = len+4).
    Solleva ``ValueError`` su dato troppo piccolo/non allineato, checksum errato o lunghezza non valida.
    """
    if len(encrypted) < 16:
        raise ValueError("dato cifrato troppo piccolo")
    msg_key = encrypted[:16]
    payload = encrypted[16:]
    if not payload or len(payload) % 16 != 0:
        raise ValueError("payload TDF non allineato a 16 byte")
    aes_key, aes_iv = _prepara_aes_oldmtp(local_key, msg_key)
    decrypted = _ige256_decrypt(payload, aes_key, aes_iv)
    if hashlib.sha1(decrypted).digest()[:16] != msg_key:
        raise ValueError("checksum non combacia (chiave o passcode errati, o dato corrotto)")
    length = int.from_bytes(decrypted[:4], "little")
    if length < 4 or length > len(decrypted):
        raise ValueError("lunghezza del record non valida (dato corrotto)")
    return decrypted[4:length]


class _QtStream:
    """Lettore minimale QtDataStream (big-endian) per i campi che servono."""

    def __init__(self, data):
        self.data = data
        self.off = 0

    def read_bytes(self, n):
        if self.off + n > len(self.data):
            raise ValueError("lettura QtStream oltre la fine")
        b = self.data[self.off:self.off + n]
        self.off += n
        return b

    def read_uint32(self):
        return int.from_bytes(self.read_bytes(4), "big")

    def read_bytearray(self):
        ln = self.read_uint32()
        if ln == 0xFFFFFFFF:
            return None
        if ln == 0:
            return b""
        return self.read_bytes(ln)


def _leggi_key_datas(data):
    """Campi di ``key_datas``: salt, key_encrypted, info_encrypted (QByteArray big-endian)."""
    r = _QtStream(data)
    salt = r.read_bytearray()
    key_encrypted = r.read_bytearray()
    try:
        info = r.read_bytearray()
    except ValueError:
        info = None
    return salt, key_encrypted, info


def _parse_blocchi(data):
    """Legge i blocchi ``DBI_*`` di tdesktop (block_id int32 BE + payload). Estrae i blocchi noti;
    gli sconosciuti sono length-prefixed e si saltano. Degrado morbido: a un disallineamento si ferma
    e restituisce quanto raccolto, senza sollevare."""
    s = io.BytesIO(data)
    out = {}
    try:
        while True:
            bid = s.read(4)
            if len(bid) != 4:
                break
            block_id = int.from_bytes(bid, "big", signed=True)
            if block_id == _DBI_USER:
                out["user_id"] = int.from_bytes(s.read(4), "big", signed=True)
                out["dc_id"] = int.from_bytes(s.read(4), "big", signed=False)
            elif block_id == _DBI_AUTO_LOCK:
                out["auto_lock"] = int.from_bytes(s.read(4), "big", signed=True)
            else:                                      # sconosciuto: length-prefixed -> salta
                lb = s.read(4)
                if len(lb) != 4:
                    break
                ln = int.from_bytes(lb, "big", signed=True)
                if ln > 0:
                    s.read(ln)
                elif ln < 0:
                    break
    except Exception:
        pass
    return out


def _decritta_file(leggi_file, nome, local_key):
    """TDF -> QByteArray(cifrato) -> ``decritta_tdf``. ``None`` se assente o illeggibile."""
    blob = leggi_file(nome)
    if not blob:
        return None
    try:
        data = leggi_tdf(blob)["data"]
        enc = _QtStream(data).read_bytearray()
        if enc is None:
            return None
        return decritta_tdf(enc, local_key)
    except ValueError:
        return None


def itera_tdata(leggi_file, elenco_nomi, passcode=""):
    """Variante streaming di `apri_tdata`: genera un record alla volta senza tenere tutti i media in RAM."""
    kd = leggi_file("key_datas")
    if not kd:
        yield {"artefatto": "errore",
               "errore": "key_datas assente: non e` un profilo Telegram Desktop"}
        return
    try:
        tdf = leggi_tdf(kd)
    except ValueError as e:
        yield {"artefatto": "errore", "errore": f"key_datas illeggibile: {e}"}
        return
    salt, key_encrypted, _info = _leggi_key_datas(tdf["data"])
    if not salt or not key_encrypted:
        yield {"artefatto": "errore", "errore": "key_datas: formato non valido"}
        return
    passcode_key = deriva_chiave_locale(passcode, salt, tdf["version"])
    try:
        local_key = decritta_tdf(key_encrypted, passcode_key)
    except ValueError:
        yield {"artefatto": "errore",
               "errore": "profilo protetto da passcode: fornire il codice corretto"}
        return
    for nome in elenco_nomi:
        if _RE_ACCOUNT.match(nome):
            dec = _decritta_file(leggi_file, nome, local_key)
            if dec is not None:
                yield {"artefatto": "telegram_account", "file": nome, **_parse_blocchi(dec)}
    for nome in ("settings", "settingss"):
        if nome in elenco_nomi:
            dec = _decritta_file(leggi_file, nome, local_key)
            if dec is not None:
                yield {"artefatto": "telegram_impostazione", "file": nome, **_parse_blocchi(dec)}
    for m in estrai_media(leggi_file, elenco_nomi, local_key):
        yield {"artefatto": "telegram_media", **m}


def apri_tdata(leggi_file, elenco_nomi, passcode=""):
    """Apre un profilo ``tdata`` e ne estrae gli artefatti presenti in locale."""
    return list(itera_tdata(leggi_file, elenco_nomi, passcode=passcode))


def _sniff_tipo(data):
    """Riconosce il tipo di media dai byte iniziali (magic)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[4:8] == b"ftyp":
        return "mp4"
    if data[:4] == b"%PDF":
        return "pdf"
    if data[:4] == b"OggS":
        return "ogg"
    return "bin"


def _decritta_tdef(blob, local_key):
    """Decifra un file di cache media TDEF (AES-256-CTR) e verifica il checksum SHA256; ritorna i
    byte del media. Solleva ``ValueError`` su magic/salt/dimensione o checksum errato."""
    if blob[:4] != _MAGIC_TDEF:
        raise ValueError("magic TDEF non valido")
    if len(local_key) < 128:
        raise ValueError("local_key troppo corta per TDEF")
    salt = blob[4:68]
    if len(salt) != 64:
        raise ValueError("salt TDEF troppo corto")
    enc = blob[68:]
    if len(enc) < 48:
        raise ValueError("contenuto TDEF troppo corto")
    real_key = hashlib.sha256(local_key[:128] + salt[:32]).digest()
    iv = hashlib.sha256(local_key[128:] + salt[32:64]).digest()[:16]
    dec = AES.new(real_key, AES.MODE_CTR, nonce=b"", initial_value=iv).decrypt(enc)
    header, data = dec[:48], dec[48:]
    atteso = hashlib.sha256(local_key + salt + header[:16]).digest()
    if header[16:48] != atteso:
        raise ValueError("checksum TDEF non combacia (chiave errata o file corrotto)")
    return data


def estrai_media(leggi_file, elenco_nomi, local_key):
    """Itera i file di cache media (percorso contenente 'cache', magic TDEF), li decifra e produce
    ``{"nome", "byte", "tipo"}``. I file non-media o non decifrabili vengono saltati (degrado morbido).
    """
    for nome in elenco_nomi:
        if "cache" not in nome.lower():
            continue
        blob = leggi_file(nome)
        if not blob or blob[:4] != _MAGIC_TDEF:
            continue
        try:
            data = _decritta_tdef(blob, local_key)
        except ValueError:
            continue
        if data[:8] == b"partial:":
            data = data[8:]
        yield {"nome": nome, "byte": data, "tipo": _sniff_tipo(data)}


_TAG_CHAT = {b"C": "telegram_contatto", b"B": "telegram_bozza", b"D": "telegram_dialogo"}


def estrai_cache_chat(data):
    """Best-effort: legge un blob DECIFRATO come sequenza di item ``tag(1) + uint16 BE len +
    testo utf16-be`` e produce ``telegram_contatto``/``telegram_bozza``/``telegram_dialogo``.
    Item con tag sconosciuto -> saltati; troncamento -> stop. Nessuna eccezione (degrado morbido).

    NB: lo storage keyed reale di tdesktop (contatti/dialoghi/bozze) ha una serializzazione
    per-tipo version-fragile non coperta dal riferimento: questo e` il framework a degrado morbido,
    da agganciare al formato reale quando sara` disponibile un `tdata` ricco di prova.
    """
    s = io.BytesIO(data)
    while True:
        tag = s.read(1)
        if len(tag) != 1:
            break
        lb = s.read(2)
        if len(lb) != 2:
            break
        ln = int.from_bytes(lb, "big")
        payload = s.read(ln)
        if len(payload) != ln:
            break
        art = _TAG_CHAT.get(tag)
        if art is None:
            continue
        yield {"artefatto": art, "testo": payload.decode("utf-16-be", "replace")}
