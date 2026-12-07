import os
import pytest

from app.motore.caso import Caso
from app.motore.facciata import Facciata
from app.motore.adattatori import adattatore_per
from app.motore.modello import Evidenza, Record
from app.motore import _percorsi

_percorsi.aggiungi_src()
from sorgente_byte import tipi_registrati  # noqa: E402

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
NTFS = os.path.join(TD, "01_dischi", "ntfs1-gen1.E01")
SMS_ZIP = os.path.join(TD, "05_mobile", "android_ffs_aleapp",
                       "testdata.smsmms.get_sms_mms_combined.anne_a15.zip")


def _rec(testo):
    return Record(id="r:" + testo[:8], evidenza_id="E", tipo_record="messaggio", estrattore="x",
                  dati={"testo": testo})


# C1 -------------------------------------------------------------
def test_ricerca_fts_caratteri_speciali(tmp_path):
    c = Caso.crea(tmp_path / "a.caso", "a")
    c.aggiungi_record([_rec("percorso C:\\Users\\jcloudy email a@b.com termine foo-bar")])
    c.chiudi()
    d = Caso.apri(tmp_path / "a.caso")
    for q in ["C:\\Users", "a@b.com", "foo-bar", 'vir"gola']:
        assert isinstance(d.query(None, q), list)      # non deve sollevare
    assert d.query(None, "jcloudy")                    # e trova comunque


# C2 -------------------------------------------------------------
def test_ricrea_caso_stessa_cartella_rifiuta(tmp_path):
    """Ricreare un caso dove ne esiste già uno NON deve riusarlo in silenzio (i record si sommerebbero
    a quelli vecchi): deve sollevare, così la UI può chiedere un altro nome."""
    Caso.crea(tmp_path / "b.caso", "b").chiudi()
    with pytest.raises(FileExistsError):
        Caso.crea(tmp_path / "b.caso", "b")


# C3 -------------------------------------------------------------
def test_contesto_ewf_registra_apritore_e01():
    if not os.path.exists(NTFS):
        pytest.skip("campione assente")
    ad = adattatore_per("ewf")
    ctx, chiudi = ad.contesto(Evidenza(id=NTFS, percorso=NTFS, formato="EWF", adattatore="ewf"))
    try:
        assert "e01" in tipi_registrati()
    finally:
        chiudi()


# I1 -------------------------------------------------------------
def test_estrai_isola_fallimento_inventario(tmp_path):
    f = Facciata()
    bad = Evidenza(id="BAD", percorso="/non/esiste/x.E01", formato="EWF", gestito=True, adattatore="ewf")
    caso = Caso.crea(tmp_path / "i1.caso", "i1")
    lav = f.estrai([{"evidenza": bad, "estrattori": ["db_app"]}], caso=caso).attendi()
    caso.chiudi()
    assert lav.stato == "finito"                       # il Lavoro non abortisce
    d = Caso.apri(tmp_path / "i1.caso")
    assert len(d.query({"tipo_record": "errore"}, None)) >= 1


# I2 -------------------------------------------------------------
def test_caso_salva_e_rilegge_voci(tmp_path):
    if not os.path.exists(SMS_ZIP):
        pytest.skip("campione assente")
    from app.ui.stato import voci_albero
    f = Facciata()
    ev = Evidenza(id=SMS_ZIP, percorso=SMS_ZIP, formato="FFS (zip)", gestito=True, adattatore="ffs")
    voci = f.inventario(ev)
    caso = Caso.crea(tmp_path / "i2.caso", "i2")
    f.estrai([{"evidenza": ev, "estrattori": ["db_app"], "voci": voci}], caso=caso).attendi()
    caso.chiudi()
    d = Caso.apri(tmp_path / "i2.caso")
    lette = d.leggi_voci()
    assert lette and any(v.percorso.endswith("mmssms.db") for v in lette)
    assert voci_albero(lette)
