import os
import sqlite3
import pytest

from app.motore.facciata import Facciata
from app.motore.caso import Caso
from app.motore.adattatori import adattatore_per
from app.motore.modello import Evidenza, Voce

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
SMS_ZIP = os.path.join(TD, "05_mobile", "android_ffs_aleapp",
                       "testdata.smsmms.get_sms_mms_combined.anne_a15.zip")


def _serve(p):
    if not os.path.exists(p):
        pytest.skip(f"campione assente: {p}")


def _evidenza_finta_con_voci():
    ev = Evidenza(id="E1", percorso="/img", formato="EWF", gestito=True, adattatore="ewf",
                  meta={"Modello": "x"})          # meta già valorizzato: salta _meta_dispositivo
    voci = [Voce(id="E1:a.txt", evidenza_id="E1", percorso="a.txt", tipo="file"),
            Voce(id="E1:b.txt", evidenza_id="E1", percorso="b.txt", tipo="file")]
    return ev, voci


def test_estrai_solo_struttura_persiste_voci_e_progresso(tmp_path):
    caso = Caso.crea(str(tmp_path / "c.caso"), "c")
    ev, voci = _evidenza_finta_con_voci()               # adattatore finto; 2 voci
    lav = Facciata().estrai([{"evidenza": ev, "estrattori": [], "voci": voci}], caso=caso).attendi()
    assert caso.conta("voci") == 2 and lav.progresso == 1.0


def _db_con_cancellati(path):
    con = sqlite3.connect(path)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE note(id INTEGER, testo TEXT)")
    con.executemany("INSERT INTO note VALUES (?, ?)",
                    [(i, f"nota numero {i} con contenuto lungo abbastanza da riempire") for i in range(1000)])
    con.commit()
    con.execute("DELETE FROM note WHERE id < 950")
    con.commit()
    con.close()


def test_estraibili_byte_e_livello_evidenza():
    _serve(SMS_ZIP)
    f = Facciata()
    ev = Evidenza(id=SMS_ZIP, percorso=SMS_ZIP, formato="FFS (zip)", gestito=True, adattatore="ffs")
    voci = f.inventario(ev)
    opz = f.estraibili(ev, voci)
    assert opz.get("db_app", 0) >= 1
    # disco -> artefatti_win; pst -> email (senza inventario)
    disco = Evidenza(id="d", percorso="d", formato="EWF", adattatore="ewf")
    assert "artefatti_win" in f.estraibili(disco, [])
    pst = Evidenza(id="p", percorso="p", formato="PST/OST", adattatore="pst")
    assert "email" in f.estraibili(pst, [])


def test_estrai_streaming_copertura(tmp_path):
    _serve(SMS_ZIP)
    f = Facciata()
    ev = Evidenza(id=SMS_ZIP, percorso=SMS_ZIP, formato="FFS (zip)", gestito=True, adattatore="ffs")
    voci = f.inventario(ev)
    caso = Caso.crea(tmp_path / "c.caso", "c")
    passi = []
    lav = f.estrai([{"evidenza": ev, "estrattori": ["db_app"], "voci": voci}],
                   avanza=lambda l: passi.append(l.progresso), caso=caso)
    lav.attendi()
    caso.chiudi()
    assert lav.stato == "finito" and passi and passi[-1] == 1.0
    assert lav.copertura.get("db_app", {}).get("ok", 0) >= 25
    d = Caso.apri(tmp_path / "c.caso")
    assert len(d.query(filtri={"tipo_record": "messaggio"}, testo=None)) == 25


def test_estrai_passa_opzioni_a_media(tmp_path, monkeypatch):
    """Le opzioni per-estrattore (es. usa_vlm per 'media') arrivano a estrai(); gli altri estrattori
    non ricevono kwargs che non conoscono."""
    from app.motore.estrattori.base import estrattore
    visto = {}

    def fake_media(voci, ctx, evidenza, usa_vlm=False, **k):
        visto["usa_vlm"] = usa_vlm
        return iter(())

    monkeypatch.setattr(estrattore("media"), "estrai", fake_media)
    f = Facciata()
    ev = Evidenza(id="E", percorso=str(tmp_path), formato="backup iTunes", adattatore="ios")  # contesto no-op
    v = Voce(id="E:img", evidenza_id="E", percorso="img.jpg", tipo="file", categoria="immagine",
             sorgente={"tipo": "file", "path": str(tmp_path / "x.jpg")})
    f.estrai([{"evidenza": ev, "estrattori": ["media"], "voci": [v],
               "opzioni": {"media": {"usa_vlm": True}}}]).attendi()
    assert visto.get("usa_vlm") is True


def test_estrai_isolamento_errore(tmp_path):
    """Review Focus: una voce rotta -> record 'errore', la voce buona viene comunque estratta."""
    buono = tmp_path / "buono.db"
    _db_con_cancellati(buono)
    f = Facciata()
    ev = Evidenza(id="E", percorso=str(tmp_path), formato="backup iTunes", adattatore="ios")  # contesto no-op
    rotta = Voce(id="E:rotta.db", evidenza_id="E", percorso="rotta.db", tipo="file",
                 sorgente={"tipo": "file", "path": "/non/esiste/x.db"})
    ok = Voce(id="E:buono.db", evidenza_id="E", percorso="buono.db", tipo="file",
              sorgente={"tipo": "file", "path": str(buono)})
    caso = Caso.crea(tmp_path / "c2.caso", "c")
    f.estrai([{"evidenza": ev, "estrattori": ["cancellati"], "voci": [rotta, ok]}], caso=caso).attendi()
    caso.chiudi()
    d = Caso.apri(tmp_path / "c2.caso")
    assert len(d.query(filtri={"tipo_record": "errore"}, testo=None)) >= 1
    assert len(d.query(filtri={"tipo_record": "record_cancellato"}, testo=None)) >= 1


def test_meta_disco_non_scambia_build_prop_per_il_dispositivo(monkeypatch):
    """Review Focus: su un'immagine disco (ewf/dfvfs) un build.prop qualunque nel filesystem
    (es. emulatore/SDK Android installato su Windows) NON deve diventare l'identità del dispositivo:
    si usa il registro di Windows, non build.prop."""
    f = Facciata()
    monkeypatch.setattr(f, "_meta_android", lambda *a, **k: {"Dispositivo": "Android SDK built for x86"})
    monkeypatch.setattr(f, "_meta_windows", lambda *a, **k: {"Dispositivo": "DESKTOP-PC", "Windows": "11"})
    disco = Evidenza(id="d", percorso="d.E01", formato="EWF", adattatore="ewf")
    assert f._meta_dispositivo(disco, ad=object(), voci=[], password=None) == {"Dispositivo": "DESKTOP-PC", "Windows": "11"}
    monkeypatch.setattr(f, "_meta_windows", lambda *a, **k: {})      # registro muto -> niente, NON ripiega su build.prop
    assert f._meta_dispositivo(disco, ad=object(), voci=[], password=None) == {}


def test_meta_mobile_usa_build_prop(monkeypatch):
    """Su un'estrazione mobile (FFS/.ab/UFDR) resta il build.prop."""
    f = Facciata()
    monkeypatch.setattr(f, "_meta_android", lambda *a, **k: {"Dispositivo": "Pixel 5"})
    ev = Evidenza(id="m", percorso="x.zip", formato="FFS (zip)", adattatore="ffs")
    assert f._meta_dispositivo(ev, ad=object(), voci=[], password=None) == {"Dispositivo": "Pixel 5"}


def test_facciata_passa_annullato_a_media(tmp_path, monkeypatch):
    """La façade passa un `annullato` callable agli estrattori che lo accettano (media/testo),
    così l'annullo cooperativo arriva anche DENTRO il pool parallelo."""
    from app.motore.estrattori.base import estrattore
    visto = {}

    def fake_media(voci, ctx, evidenza, usa_vlm=False, workers=None, annullato=None, **k):
        visto["annullato"] = annullato
        return iter(())

    monkeypatch.setattr(estrattore("media"), "estrai", fake_media)
    f = Facciata()
    ev = Evidenza(id="E", percorso=str(tmp_path), formato="backup iTunes", adattatore="ios")  # contesto no-op
    v = Voce(id="E:img", evidenza_id="E", percorso="img.jpg", tipo="file", categoria="immagine",
             sorgente={"tipo": "file", "path": str(tmp_path / "x.jpg")})
    f.estrai([{"evidenza": ev, "estrattori": ["media"], "voci": [v]}]).attendi()
    assert callable(visto.get("annullato"))


def test_facciata_non_rompe_estrattori_senza_annullato(tmp_path):
    """Review Focus: cancellati (firma a 3 argomenti, niente `annullato`) non deve ricevere il
    kwarg: l'estrazione completa senza TypeError e produce i record."""
    buono = tmp_path / "note.db"
    _db_con_cancellati(buono)
    f = Facciata()
    ev = Evidenza(id="E", percorso=str(tmp_path), formato="backup iTunes", adattatore="ios")  # contesto no-op
    v = Voce(id="E:note.db", evidenza_id="E", percorso="note.db", tipo="file",
             sorgente={"tipo": "file", "path": str(buono)})
    lav = f.estrai([{"evidenza": ev, "estrattori": ["cancellati"], "voci": [v]}]).attendi()
    assert lav.stato == "finito"
    assert lav.copertura.get("cancellati", {}).get("ok", 0) >= 1


def test_facciata_inventario_passa_con_hash():
    """La façade inoltra la scelta della checkbox (con/senza hashing) all'adattatore."""
    from app.motore.adattatori import base
    visto = {}

    class _StubCH(base.Adattatore):
        nome = "stub_con_hash"

        def inventario(self, evidenza, password=None, con_hash=True):
            visto["con_hash"] = con_hash
            return []

    base.registra(_StubCH())
    f = Facciata()
    ev = Evidenza(id="x", percorso="x", formato="X", adattatore="stub_con_hash")
    f.inventario(ev, con_hash=False)
    assert visto["con_hash"] is False


def test_meta_ios_fs_legge_i_plist(tmp_path):
    """Su un FFS iOS, _meta_ios_fs ricava l'identità dai plist di SISTEMA (SystemVersion.plist +
    SystemConfiguration/preferences.plist), ignorando i tanti Preferences.plist dei bundle."""
    import plistlib
    sv = tmp_path / "SystemVersion.plist"
    sv.write_bytes(plistlib.dumps({"ProductName": "iPhone OS", "ProductVersion": "16.1.2",
                                   "ProductBuildVersion": "20B110"}))
    pf = tmp_path / "preferences.plist"
    pf.write_bytes(plistlib.dumps({"Model": "N104AP",
                                   "System": {"System": {"ComputerName": "This Is's iPhone"}}}))
    voci = [
        Voce(id="v1", evidenza_id="E", tipo="file",
             percorso="filesystem1/System/Library/CoreServices/SystemVersion.plist",
             sorgente={"tipo": "file", "path": str(sv)}),
        Voce(id="v2", evidenza_id="E", tipo="file",
             percorso="filesystem2/preferences/SystemConfiguration/preferences.plist",
             sorgente={"tipo": "file", "path": str(pf)}),
        Voce(id="v3", evidenza_id="E", tipo="file",            # distrattore: Preferences.plist di bundle
             percorso="filesystem1/System/Library/PreferenceBundles/x.bundle/Preferences.plist",
             sorgente={"tipo": "file", "path": str(sv)}),
    ]

    class _Stub:
        def contesto(self, ev, password=None):
            return {}, (lambda: None)

    f = Facciata()
    ev = Evidenza(id="E", percorso=str(tmp_path), formato="FFS (zip)", adattatore="ffs")
    assert f._meta_ios_fs(ev, _Stub(), voci, None) == {
        "Dispositivo": "This Is's iPhone", "Modello": "N104AP", "iOS": "16.1.2 (20B110)"}


def test_meta_dispositivo_ffs_ios_quando_build_prop_assente(monkeypatch):
    """Su un FFS senza build.prop (iOS), _meta_dispositivo ripiega sui plist iOS; se build.prop
    c'è (Android), vince quello (già coperto da test_meta_mobile_usa_build_prop)."""
    f = Facciata()
    monkeypatch.setattr(f, "_meta_android", lambda *a, **k: {})
    monkeypatch.setattr(f, "_meta_ios_fs", lambda *a, **k: {"iOS": "16.1.2 (20B110)"})
    ev = Evidenza(id="m", percorso="x.zip", formato="FFS (zip)", adattatore="ffs")
    assert f._meta_dispositivo(ev, ad=object(), voci=[], password=None) == {"iOS": "16.1.2 (20B110)"}


def test_leggi_carvato_legge_dentro_caso(tmp_path):
    caso = tmp_path / "x.caso"
    (caso / "carvati" / "E").mkdir(parents=True)
    (caso / "carvati" / "E" / "f00001.jpg").write_bytes(b"\xff\xd8\xff")
    byte = Facciata().leggi_carvato(str(caso), "carvati/E/f00001.jpg")
    assert byte.startswith(b"\xff\xd8\xff")


def test_leggi_carvato_rifiuta_fuori_caso(tmp_path):
    caso = tmp_path / "x.caso"
    caso.mkdir()
    with pytest.raises((ValueError, OSError)):
        Facciata().leggi_carvato(str(caso), "../../etc/passwd")   # niente path traversal


def test_leggi_carvato_legge_media_telegram(tmp_path):
    # i media Telegram Desktop decifrati stanno in <caso>/telegram_desktop/ e devono essere leggibili
    caso = tmp_path / "x.caso"
    (caso / "telegram_desktop" / "E").mkdir(parents=True)
    (caso / "telegram_desktop" / "E" / "m00001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    byte = Facciata().leggi_carvato(str(caso), "telegram_desktop/E/m00001.png")
    assert byte.startswith(b"\x89PNG")
