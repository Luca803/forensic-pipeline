"""
Test del modulo puro `telegram_desktop` (decifratura/parsing di un profilo Telegram Desktop `tdata`).

Strategia: builder SINTETICO con plaintext noto (round-trip) + FIXTURE REALI (byte Telegram
autentici) per validare il formato. Le due fixture sono prese dal repo MIT `Dmeetrogon/TGArtifacts`
(tests/fixtures/{key_datas_modern,sample.tdef}) ed embeddate in base64 perche` `test_data/` non e`
versionato. Uso come riferimento, non codice copiato.
"""
import base64
import hashlib
import os
import struct

import pytest
from Crypto.Cipher import AES

from app.motore import _percorsi
_percorsi.aggiungi_src()
import telegram_desktop  # noqa: E402

# --- fixture reali (MIT, Dmeetrogon/TGArtifacts) -------------------------------------------------
# key_datas_modern: contenitore TDF reale (TDF$ + versione 6006002 + salt/keyEncrypted/salt + md5).
_KEY_DATAS_B64 = (
    "VERGJPKkWwAAAAAgkB4r02IUUhhYHH/HrFzgJOgMb8c9LMgdadsZr176aUkAAAEgBuSPxpYEO516NZIL4mAtzEAHaZ10"
    "lRO6v9FROUfDnmIAUwMg2mjFFoWNKOLrtpqdJinwKrEikYNeq6nrdUeKoobgeDl4pJ8lR+43WAyQFZ3VFNAGhG28Q4jW"
    "bSCv5RCp52OxZavUrCo/SiYSfo5vjtdtDHl7h7TaE+iQ6aAbQRVWwNsxmDaOVf+LoFio/52j41rZwB70aTLv+16EiY+cg"
    "TgmcI6ZCK4gbanwdBcIFgSFcx2Eg4BrwDrOq/oVjxU9T+yZcqeFaSiR4ScftfD41VuABdwy+byJNZCiOEUVNo0EtFsip"
    "E2E3LCVnB+5XXnx6yoGZwHJNP+DBTm9vcKyXQgfQtLTKlMuHGAbT4Nk48+2rH+xVbK77BOUTBg97yMOAAAAILkSdTDk8f"
    "7FewRjE1Hpmzh/IJ6s1ggJt2y5mw4xnFTlbzG9N6Yl3q2uL/5ehzfiaA=="
)
# sample.tdef: contenitore della cache media (TDEF) reale — usata dal Task 5.
_SAMPLE_TDEF_B64 = (
    "VERFRith+j9E/wjR1E/O6OeMbjsTmz+dy8x7nk4drFgDAAqy97D5xXvaSM4nxktdjQ+Q4JL3dgUCR5Meni8249uzlN81"
    "IyhGLPZygUzlu57WN0AWU2JyEfeMcj86TdebT5I/+4i6/YzYLYjKUD35ULAleuk2706BmTGw3q/sExaVjJ045mHMXkEmg"
    "flVe4iTEFyNlADmYX7z/kM+zTLPq7mT6kAK/txdoQWcBH00h/hyOB5xE0RN5BX3C7BVvSpgUj7iGrflHNlqi6x4CImL6D"
    "zJ7fRdWGIRAMv7cQqqeNPs14UNOeMIsn703OcyFKVjcv0K0JZ15V5LQDSbEH8TcLTMld+qKc3eWWluzOfeI8h57vxZ+hg"
    "LSeorDUSdg5S9m+G2Vwvh8Gq9y7ojfx3y/I0SlKjRox6s21EFHP1H8xiYlRl4/53nux2sL1G2R+B24wpRygdsrJSOWype"
    "uptccEClkkaveSJikvMmnr5aR7uXvXXDN+UusIOjpAcC0rUNie6kdDyWiXAZtvdKn0jzi3H4Jj3zunQ2yybOAzu4yzivD"
    "MJ4oD6/imXOAupLtRLuzF0s8vzAyuwAwOi/vhk506zvJBt80dWt1Lud+T7DhTIP0ldATGuNYJ5zZpZZK0WvfynWfc+W7z"
    "shYWQJDiLFWVk2mK1OkeHfnDFPRO9F8RqkesQi6qhiRTPWQXdwTwDsDlqQEKXqIhMsyU+x0ufONT9TAop1QdrBLreJl5n"
    "8ZJSFh8KWkZdzknr/zZsZtH2TpiRg0Z+V+O9MLwi2RbMoof+ssio0gnKXrxb6fmkPn5oxj73Fx6wcE/Qdgdwsm28rWsOW"
    "N2Yrm0sjwFhPmgXWi7nhA96EpnBYxznCKj3MH25TwPvXk5mAiRJ+MP3tR95aS3u/mgAK++GNTPXII15JwB0Bxuk="
)


def _costruisci_tdf(version, payload):
    """Contenitore TDF sintetico: TDF$ + versione(LE) + payload + md5(payload+size+version+magic)."""
    magic = b"TDF$"
    ver = struct.pack("<I", version)
    md5 = hashlib.md5(payload + len(payload).to_bytes(4, "little") + ver + magic).digest()
    return magic + ver + payload + md5


def _cifra_tdf(data, local_key):
    """Inverso di `decritta_tdf`: prefisso lunghezza (len+4) LE, padding a 16, msg_key = sha1(pt)[:16],
    IGE-encrypt. Builder sintetico per i round-trip (usa le primitive del modulo)."""
    prefix = struct.pack("<I", len(data) + 4)
    plaintext = prefix + data
    pad = (16 - len(plaintext) % 16) % 16
    plaintext += os.urandom(pad)
    msg_key = hashlib.sha1(plaintext).digest()[:16]
    aes_key, aes_iv = telegram_desktop._prepara_aes_oldmtp(local_key, msg_key)
    return msg_key + telegram_desktop._ige256_encrypt(plaintext, aes_key, aes_iv)


def _qba(b):
    """Serializzazione QByteArray di Qt: uint32 BE (lunghezza) + byte."""
    return struct.pack(">I", len(b)) + b


def _qba_null():
    return struct.pack(">I", 0xFFFFFFFF)


def _costruisci_tdata(account, impostazioni=None, passcode="", version=3001014):
    """Costruisce un `tdata` SINTETICO in FORMATO REALE tdesktop (cosi` il test esercita il parser
    vero): key_datas (salt/key_encrypted/info) + file account `<16hex>s` con blocco DBI_USER +
    eventuale `settings`. Ritorna {nome_file: byte}."""
    local_key = os.urandom(256)
    salt = os.urandom(32)
    passcode_key = telegram_desktop.deriva_chiave_locale(passcode, salt, version)
    key_encrypted = _cifra_tdf(local_key, passcode_key)
    files = {"key_datas": _costruisci_tdf(version, _qba(salt) + _qba(key_encrypted) + _qba_null())}
    accounts = account if isinstance(account, list) else [account]
    for i, acc in enumerate(accounts):
        blocchi = (struct.pack(">i", telegram_desktop._DBI_USER)
                   + struct.pack(">i", acc["user_id"]) + struct.pack(">I", acc["dc"]))
        files[f"{i:016X}s"] = _costruisci_tdf(version, _qba(_cifra_tdf(blocchi, local_key)))
    if impostazioni:
        sblocchi = (struct.pack(">i", telegram_desktop._DBI_AUTO_LOCK)
                    + struct.pack(">i", impostazioni.get("auto_lock", 60)))
        files["settings"] = _costruisci_tdf(version, _qba(_cifra_tdf(sblocchi, local_key)))
    return files


_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def _costruisci_tdef(data, local_key):
    """Inverso di `_decritta_tdef`: TDEF + salt(64) + AES-256-CTR(header[16] + checksum[32] + data)."""
    salt = os.urandom(64)
    real_key = hashlib.sha256(local_key[:128] + salt[:32]).digest()
    iv = hashlib.sha256(local_key[128:] + salt[32:64]).digest()[:16]
    data_part = b"\x00" * 16
    checksum = hashlib.sha256(local_key + salt + data_part).digest()
    plaintext = data_part + checksum + data
    enc = AES.new(real_key, AES.MODE_CTR, nonce=b"", initial_value=iv).encrypt(plaintext)
    return b"TDEF" + salt + enc


def _item_chat(tag, testo):
    """Item sintetico della cache chat: tag(1) + uint16 BE lunghezza + testo utf16-be."""
    b = testo.encode("utf-16-be")
    return tag + struct.pack(">H", len(b)) + b


class TestLeggiTdf:
    def test_tdf_valido_sintetico(self):
        blob = _costruisci_tdf(3001014, b"\x00" * 32)
        r = telegram_desktop.leggi_tdf(blob)
        assert r["version"] == 3001014
        assert r["data"] == b"\x00" * 32
        assert r["md5_valid"]

    def test_tdf_fixture_reale(self):
        r = telegram_desktop.leggi_tdf(base64.b64decode(_KEY_DATAS_B64))
        assert r["md5_valid"]
        assert r["version"] == 6006002

    def test_tdf_magic_errato(self):
        with pytest.raises(ValueError, match="magic"):
            telegram_desktop.leggi_tdf(b"XXXX" + b"\x00" * 24)

    def test_tdf_troncato(self):
        with pytest.raises(ValueError, match="piccolo"):
            telegram_desktop.leggi_tdf(b"TDF$" + b"\x00" * 10)

    def test_tdf_md5_corrotto(self):
        blob = _costruisci_tdf(3001014, b"\x00" * 32)
        corrotto = blob[:-1] + bytes([(blob[-1] + 1) % 256])
        with pytest.raises(ValueError, match="md5"):
            telegram_desktop.leggi_tdf(corrotto)


class TestDerivaChiave:
    def test_moderno_senza_passcode_deterministico(self):
        salt = b"\xab" * 32
        k = telegram_desktop.deriva_chiave_locale("", salt, 3001014)
        atteso = hashlib.pbkdf2_hmac("sha512", hashlib.sha512(salt + b"" + salt).digest(), salt, 1, 136)
        assert k == atteso
        assert len(k) == 136

    def test_moderno_con_passcode_riferimento(self):
        salt = b"\xcc" * 32
        pw = "testpass"
        pre = hashlib.sha512(salt + pw.encode("utf-8") + salt).digest()
        atteso = hashlib.pbkdf2_hmac("sha512", pre, salt, 100000, 136)
        assert telegram_desktop.deriva_chiave_locale(pw, salt, 3001014) == atteso

    def test_legacy_lunghezza(self):
        k = telegram_desktop.deriva_chiave_locale("", b"\x01" * 32, 1000000)
        assert len(k) == 136

    def test_salt_diverso_chiave_diversa(self):
        k1 = telegram_desktop.deriva_chiave_locale("hello", b"\x01" * 32, 3001014)
        k2 = telegram_desktop.deriva_chiave_locale("hello", b"\x02" * 32, 3001014)
        assert k1 != k2


class TestDecrittaTdf:
    def test_roundtrip_chiave_corretta(self):
        lk = os.urandom(256)
        orig = b"Ciao, Telegram!"
        assert telegram_desktop.decritta_tdf(_cifra_tdf(orig, lk), lk) == orig

    def test_chiave_errata_solleva(self):
        lk1 = os.urandom(256)
        lk2 = os.urandom(256)
        with pytest.raises(ValueError, match="checksum"):
            telegram_desktop.decritta_tdf(_cifra_tdf(b"segreto", lk1), lk2)

    def test_roundtrip_varie_dimensioni(self):
        lk = os.urandom(256)
        for n in (1, 16, 100, 1000):
            orig = os.urandom(n)
            assert telegram_desktop.decritta_tdf(_cifra_tdf(orig, lk), lk) == orig

    def test_lunghezza_eccessiva_solleva(self):
        lk = os.urandom(256)
        plaintext = struct.pack("<I", 99999) + b"\x00" * 12
        msg_key = hashlib.sha1(plaintext).digest()[:16]
        aes_key, aes_iv = telegram_desktop._prepara_aes_oldmtp(lk, msg_key)
        enc = msg_key + telegram_desktop._ige256_encrypt(plaintext, aes_key, aes_iv)
        with pytest.raises(ValueError, match="lunghezza"):
            telegram_desktop.decritta_tdf(enc, lk)


class TestApriTdata:
    def test_identita_e_impostazioni(self):
        tdata = _costruisci_tdata({"user_id": 123, "dc": 2}, impostazioni={"auto_lock": 60})
        recs = telegram_desktop.apri_tdata(tdata.get, list(tdata))
        assert any(r["artefatto"] == "telegram_account" and r["user_id"] == 123 and r["dc_id"] == 2
                   for r in recs)
        assert any(r["artefatto"] == "telegram_impostazione" for r in recs)

    def test_passcode_fornito_corretto(self):
        tdata = _costruisci_tdata({"user_id": 7, "dc": 1}, passcode="segreta")
        recs = telegram_desktop.apri_tdata(tdata.get, list(tdata), passcode="segreta")
        assert any(r.get("user_id") == 7 for r in recs)

    def test_passcode_mancante_errore_gentile(self):
        tdata = _costruisci_tdata({"user_id": 7, "dc": 1}, passcode="segreta")
        recs = telegram_desktop.apri_tdata(tdata.get, list(tdata))  # passcode vuoto -> errato
        assert any(r["artefatto"] == "errore" for r in recs)
        assert all(r["artefatto"] != "telegram_account" for r in recs)

    def test_multi_account(self):
        tdata = _costruisci_tdata([{"user_id": 1, "dc": 1}, {"user_id": 2, "dc": 2}])
        recs = telegram_desktop.apri_tdata(tdata.get, list(tdata))
        account = [r for r in recs if r["artefatto"] == "telegram_account"]
        assert len(account) == 2

    def test_fixture_reale_decifra_local_key(self):
        # key_datas_modern REALE e` senza passcode: l'intera catena (TDF + KDF + oldmtp + IGE)
        # recupera una local key da 256 byte da byte Telegram autentici -> validazione end-to-end.
        tdf = telegram_desktop.leggi_tdf(base64.b64decode(_KEY_DATAS_B64))
        salt, key_enc, _info = telegram_desktop._leggi_key_datas(tdf["data"])
        passcode_key = telegram_desktop.deriva_chiave_locale("", salt, tdf["version"])
        local_key = telegram_desktop.decritta_tdf(key_enc, passcode_key)
        assert len(local_key) == 256


class TestEstraiMedia:
    def test_media_sintetico_recuperato(self):
        lk = os.urandom(256)
        files = {"user_data/cache/0/aaa": _costruisci_tdef(_PNG, lk), "key_datas": b"x"}
        media = list(telegram_desktop.estrai_media(files.get, list(files), lk))
        assert len(media) == 1
        assert media[0]["byte"] == _PNG
        assert media[0]["tipo"] == "png"

    def test_cache_vuota_nessun_media(self):
        files = {"key_datas": b"x", "settings": b"y"}
        assert list(telegram_desktop.estrai_media(files.get, list(files), os.urandom(256))) == []

    def test_tdef_fixture_formato(self):
        # sample.tdef REALE: senza la local key giusta non si decifra, ma il contenitore (magic TDEF
        # + salt 64 + CTR) viene parsato e fallisce solo al checksum -> la pipeline gira su byte reali.
        blob = base64.b64decode(_SAMPLE_TDEF_B64)
        assert blob[:4] == b"TDEF"
        with pytest.raises(ValueError, match="checksum"):
            telegram_desktop._decritta_tdef(blob, os.urandom(256))


class TestCacheChat:
    def test_contatti_e_bozze_sintetici(self):
        blob = _item_chat(b"C", "Mario Rossi") + _item_chat(b"B", "bozza non inviata")
        recs = list(telegram_desktop.estrai_cache_chat(blob))
        assert any(r["artefatto"] == "telegram_contatto" and r["testo"] == "Mario Rossi" for r in recs)
        assert any(r["artefatto"] == "telegram_bozza" and r["testo"] == "bozza non inviata" for r in recs)

    def test_tipo_sconosciuto_saltato(self):
        blob = _item_chat(b"C", "Tizio") + _item_chat(b"?", "ignoto") + _item_chat(b"B", "bz")
        recs = list(telegram_desktop.estrai_cache_chat(blob))
        assert [r["artefatto"] for r in recs] == ["telegram_contatto", "telegram_bozza"]
