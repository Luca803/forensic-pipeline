"""Item 2 (F0 - catena di custodia): l'EwfAdattatore deve **registrare l'hash di
acquisizione** (quello scritto dal tool nell'header EWF) in ``evidenza.meta`` e,
**solo quando ``con_hash`` e' attivo**, eseguire la **verifica d'integrita'**
(confronto calcolato-vs-registrato, che rilegge l'intera immagine).

Il raccordo si testa con un mock di ``inventario_e01`` (serve l'ambiente forense -> Docker).
"""
from app.motore import _percorsi
_percorsi.aggiungi_src()
import e01_reader  # noqa: E402
from app.motore.adattatori.ewf import EwfAdattatore  # noqa: E402
from app.motore.modello import Evidenza  # noqa: E402


def _evidenza():
    return Evidenza(id="ev1", percorso="/caso/disco.E01", formato="EWF")


def test_registra_hash_acquisizione_e_verifica_con_hash(monkeypatch):
    chiamata = {}

    def finto_inventario(path, **kw):
        chiamata.update(kw)
        return ([], {"evidenza": "disco",
                     "hash_evidenza": {"md5": "deadbeef", "sha1": "cafe"},
                     "integrita": {"ok": True, "atteso": "deadbeef", "calcolato": "deadbeef"}})

    monkeypatch.setattr(e01_reader, "inventario_e01", finto_inventario)
    ev = _evidenza()
    EwfAdattatore().inventario(ev, con_hash=True)

    assert ev.meta.get("hash_evidenza") == {"md5": "deadbeef", "sha1": "cafe"}
    assert ev.meta.get("integrita") == {"ok": True, "atteso": "deadbeef", "calcolato": "deadbeef"}
    assert chiamata.get("verifica") is True      # con_hash=True -> verifica attiva


def test_senza_con_hash_registra_hash_ma_non_verifica(monkeypatch):
    chiamata = {}

    def finto_inventario(path, **kw):
        chiamata.update(kw)
        return ([], {"evidenza": "disco", "hash_evidenza": {"md5": "deadbeef"}})

    monkeypatch.setattr(e01_reader, "inventario_e01", finto_inventario)
    ev = _evidenza()
    EwfAdattatore().inventario(ev, con_hash=False)

    assert ev.meta.get("hash_evidenza") == {"md5": "deadbeef"}   # sempre registrato (gratis, dall'header)
    assert "integrita" not in ev.meta                            # niente verifica pesante
    assert chiamata.get("verifica") is False


def test_preserva_meta_preesistente(monkeypatch):
    def finto_inventario(path, **kw):
        return ([], {"hash_evidenza": {"md5": "deadbeef"}})

    monkeypatch.setattr(e01_reader, "inventario_e01", finto_inventario)
    ev = _evidenza()
    ev.meta = {"source_sha256": "pre-esistente"}
    EwfAdattatore().inventario(ev, con_hash=False)

    assert ev.meta.get("source_sha256") == "pre-esistente"       # non sovrascritto
    assert ev.meta.get("hash_evidenza") == {"md5": "deadbeef"}
