from app.ui.stato import StatoApp, voci_albero, toggle_selezione
from app.motore.modello import Voce


def _v(perc, utilita=None):
    return Voce(id="E:" + perc, evidenza_id="E", percorso=perc, tipo="file", utilita=utilita)


def test_voci_albero_annidamento_e_segni():
    voci = [_v("HomeDomain/sms.db", "da_approfondire"), _v("HomeDomain/foto.jpg", "utile")]
    albero = voci_albero(voci)
    assert len(albero) == 1 and albero[0]["label"].endswith("HomeDomain")
    etichette = {n["label"] for n in albero[0]["children"]}
    assert "? sms.db" in etichette and "✓ foto.jpg" in etichette


def test_toggle_selezione():
    st = StatoApp()
    assert toggle_selezione(st, "E", "db_app") is True      # aggiunge
    assert "db_app" in st.selezione["E"]
    assert toggle_selezione(st, "E", "db_app") is False     # rimuove
    assert "db_app" not in st.selezione["E"]
