import os
import json
import sqlite3
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.estrattori import estrattore
from app.motore.modello import Evidenza, Voce
from app.motore import _percorsi

_percorsi.aggiungi_src()
import parsing_app  # noqa: E402

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
SMS_ZIP = os.path.join(TD, "05_mobile", "android_ffs_aleapp",
                       "testdata.smsmms.get_sms_mms_combined.anne_a15.zip")
WA_ZIP = os.path.join(TD, "05_mobile", "testdata.whatsApp.whatsAppMessages.josh_ios15_ffs.zip")


def _serve(p):
    if not os.path.exists(p):
        pytest.skip(f"campione assente: {p}")


def test_risolvi_voce_media_per_suffisso_e_nome():
    """Il percorso-media relativo del DB va mappato alla Voce del file nell'estrazione:
    prima per suffisso del percorso, poi per nome file (gli UUID dei media WhatsApp sono unici)."""
    from app.motore.estrattori.db_app import _risolvi_voce
    voci = [Voce(id="v1", evidenza_id="E", percorso="fs/mobile/App/Media/jid/d/0/uuid-123.jpg",
                 sorgente={"tipo": "zip", "membro": "m"}),
            Voce(id="v2", evidenza_id="E", percorso="fs/other/x.txt")]
    assert _risolvi_voce("Media/jid/d/0/uuid-123.jpg", voci).id == "v1"   # suffisso esatto
    assert _risolvi_voce("altro/posto/uuid-123.jpg", voci).id == "v1"     # nome file unico
    assert _risolvi_voce("Media/jid/d/0/manca.jpg", voci) is None
    assert _risolvi_voce("", voci) is None


def test_db_app_whatsapp_media_ios():
    """Integrazione: dal ChatStorage reale escono i messaggi-media con percorso e tipo;
    i file multimediali non sono nell'estratto, quindi voce_id resta non risolto."""
    _serve(WA_ZIP)
    ev = Evidenza(id=WA_ZIP, percorso=WA_ZIP, formato="FFS (zip)", gestito=True, adattatore="ffs")
    ad = adattatore_per("ffs")
    voci = ad.inventario(ev)
    ctx, chiudi = ad.contesto(ev)
    try:
        recs = list(estrattore("db_app").estrai(voci, ctx, ev))
    finally:
        chiudi()
    media = [r for r in recs if r.tipo_record == "messaggio" and r.dati.get("media")]
    assert len(media) == 2
    assert all(r.dati.get("media_tipo") == "immagine" for r in media)
    assert all(str(r.dati["media"]).endswith(".jpg") for r in media)
    assert all(r.voce_id is None for r in media)          # file media assenti -> non risolti
    assert any(r.tipo_record == "messaggio" and not r.dati.get("media") for r in recs)  # testo ancora presente


def test_db_app_sms_ground_truth():
    """parsing via estrattore: gli SMS del ritaglio ALEAPP anne_a15 == 25 (ground truth validata)."""
    _serve(SMS_ZIP)
    ev = Evidenza(id=SMS_ZIP, percorso=SMS_ZIP, formato="FFS (zip)", gestito=True, adattatore="ffs")
    ad = adattatore_per("ffs")
    voci = ad.inventario(ev)
    ctx, chiudi = ad.contesto(ev)
    try:
        recs = list(estrattore("db_app").estrai(voci, ctx, ev))
    finally:
        chiudi()
    messaggi = [r for r in recs if r.tipo_record == "messaggio"]
    assert len(messaggi) == 25


def test_cancellati_recupera_riga_eliminata(tmp_path):
    """record_cancellati, via l'estrattore, recupera una riga DELETE da uno SQLite (secure_delete off)."""
    db = tmp_path / "note.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE note(id INTEGER, testo TEXT)")
    con.executemany("INSERT INTO note VALUES (?, ?)",
                    [(i, f"nota numero {i} con contenuto abbastanza lungo da occupare spazio") for i in range(1000)])
    con.commit()
    con.execute("DELETE FROM note WHERE id < 950")   # libera pagine intere -> cancellati recuperabili
    con.commit()
    con.close()

    ev = Evidenza(id="E1", percorso=str(tmp_path), formato="?", adattatore="?")
    voce = Voce(id="E1:note.db", evidenza_id="E1", percorso=str(db), tipo="file",
                sorgente={"tipo": "file", "path": str(db)})
    recs = list(estrattore("cancellati").estrai([voce], {}, ev))
    testo = " ".join(json.dumps(r.dati, ensure_ascii=False) for r in recs)
    assert "nota numero 7 " in testo


def test_cancellati_attribuisce_tabella_e_nomi(tmp_path):
    """Passando lo schema, i record recuperati sono ATTRIBUITI alla tabella e i valori prendono
    il nome della colonna (campo `campi`): niente più 'tabella ignota' + valori posizionali."""
    db = tmp_path / "msgs.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE sms(numero TEXT, corpo TEXT)")
    con.executemany("INSERT INTO sms VALUES (?, ?)",
                    [(f"33300000{i:02d}", f"messaggio di prova numero {i} abbastanza lungo") for i in range(500)])
    con.commit()
    con.execute("DELETE FROM sms WHERE rowid < 480")     # libera pagine intere
    con.commit()
    con.close()

    ev = Evidenza(id="E1", percorso=str(tmp_path), formato="?", adattatore="?")
    voce = Voce(id="E1:msgs.db", evidenza_id="E1", percorso=str(db), tipo="file",
                sorgente={"tipo": "file", "path": str(db)})
    recs = list(estrattore("cancellati").estrai([voce], {}, ev))
    con_campi = [r for r in recs if isinstance(r.dati.get("campi"), dict)]
    assert con_campi, "nessun record attribuito alla tabella"
    r = con_campi[0]
    assert r.dati["tabella"] == "sms"
    assert set(r.dati["campi"]) == {"numero", "corpo"}          # valori col nome di colonna
    assert "messaggio di prova" in r.dati["campi"]["corpo"]


def test_descrizione_blob_leggibile():
    """Un BLOB non diventa un opaco '<blob 10B>': tipo noto o esadecimali per quelli minuscoli."""
    from app.motore.estrattori.cancellati import _descrivi_blob, _safe
    assert "PNG" in _descrivi_blob(b"\x89PNG\r\n\x1a\n\x00\x00")
    assert "plist binario Apple" in _descrivi_blob(b"bplist00\x01\x02")
    assert _descrivi_blob(b"\x01\x02\x03") == "[binario 3 byte: 01 02 03]"
    assert _safe(b"\x01\x02") == "[binario 2 byte: 01 02]" and _safe("ciao\x00") == "ciao"


def test_apri_db_vede_il_wal(tmp_path):
    """Review Focus: un DB con -wal non consolidato non deve perdere i record del wal."""
    db = str(tmp_path / "x.db")
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t(x TEXT)")
    con.execute("INSERT INTO t VALUES ('vivo_nel_wal')")
    con.commit()
    dati = open(db, "rb").read()
    wal = open(db + "-wal", "rb").read()      # il -wal esiste finché non c'è checkpoint
    con.close()

    con2, percorsi = parsing_app.apri_db(dati, siblings={"-wal": wal})
    try:
        righe = con2.execute("SELECT x FROM t").fetchall()
    finally:
        con2.close()
    assert ("vivo_nel_wal",) in righe
