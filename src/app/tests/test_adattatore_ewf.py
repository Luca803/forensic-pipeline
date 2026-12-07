import os
import pytest

from app.motore.adattatori import adattatore_per
from app.motore.adattatori.ewf import EwfAdattatore
from app.motore.modello import Evidenza
from app.motore import _percorsi

_percorsi.aggiungi_src()
import e01_reader  # noqa: E402

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
IMG = os.path.join(TD, "01_dischi", "ntfs1-gen1.E01")


def _serve():
    if not os.path.exists(IMG):
        pytest.skip(f"campione assente: {IMG}")


def _ev():
    return Evidenza(id=IMG, percorso=IMG, formato="EWF", gestito=True, adattatore="ewf")


def test_inventario_e01_schema_e_efs():
    _serve()
    voci, meta = e01_reader.inventario_e01(IMG)
    assert voci and "hash_evidenza" in meta
    file_voci = [v for v in voci if v["tipo_voce"] == "file"]
    assert any(v.get("sorgente") and v["sorgente"].get("tipo") == "e01" for v in file_voci)
    # non-regressione: l'NTFS di ntfs1-gen1 contiene file EFS cifrati -> cifrato=True
    assert any(v.get("cifrato") for v in file_voci)


def test_ewf_adattatore_inventario_e_fs_tsk():
    _serve()
    ad = adattatore_per("ewf")
    assert isinstance(ad, EwfAdattatore)
    voci = ad.inventario(_ev())
    assert voci and any(v.sorgente and v.sorgente.get("tipo") == "e01" for v in voci)
    img, partizioni = ad.fs_tsk(_ev())
    assert len(partizioni) >= 1


def test_inventario_e01_senza_hash():
    """con_hash=False: inventario veloce, niente hash dei file; l'EFS (cifratura) resta rilevata."""
    _serve()
    voci, _ = e01_reader.inventario_e01(IMG, con_hash=False)
    file_voci = [v for v in voci if v["tipo_voce"] == "file"]
    assert file_voci
    assert all(v["hash"] is None for v in file_voci)          # nessun hash calcolato
    assert any(v.get("cifrato") for v in file_voci)           # EFS ancora rilevata (non dipende dall'hash)


def test_inventario_e01_con_hash_default():
    """Default = con hash: i file portano md5/sha1/sha256 (comportamento storico, per CLI/deduplica)."""
    _serve()
    voci, _ = e01_reader.inventario_e01(IMG)
    file_voci = [v for v in voci if v["tipo_voce"] == "file"]
    assert any(v["hash"] and v["hash"].get("sha256") for v in file_voci)


def test_ewf_inventario_inoltra_con_hash(monkeypatch):
    """L'adattatore ewf inoltra con_hash, sniff_mime e verifica a e01_reader.inventario_e01
    (verifica segue con_hash: la verifica d'integrita' F0 rilegge l'intera immagine)."""
    visto = {}

    def fake_inv(percorso, con_hash=True, sniff_mime=True, verifica=False):
        visto["con_hash"] = con_hash
        visto["sniff_mime"] = sniff_mime
        visto["verifica"] = verifica
        return [], {}

    monkeypatch.setattr(e01_reader, "inventario_e01", fake_inv)
    adattatore_per("ewf").inventario(_ev(), con_hash=False)
    assert visto["con_hash"] is False and visto["sniff_mime"] is True
    assert visto["verifica"] is False      # con_hash=False -> niente verifica pesante


def test_inventario_e01_veloce_non_legge_contenuti(monkeypatch):
    """Modalità veloce (con_hash=False, sniff_mime=False): NESSUNA lettura del contenuto dei file
    (né hash né sniff MIME). La categoria si ricava dall'estensione."""
    _serve()

    def boom(*a, **k):
        raise AssertionError("in modalità veloce non si deve leggere il contenuto dei file")

    monkeypatch.setattr(e01_reader, "calculate_hash", boom)
    monkeypatch.setattr(e01_reader, "rileva_tipo", boom)
    voci, _ = e01_reader.inventario_e01(IMG, con_hash=False, sniff_mime=False)  # non deve sollevare
    file_voci = [v for v in voci if v["tipo_voce"] == "file"]
    assert file_voci
    assert any(v.get("categoria") for v in file_voci)            # categoria dall'estensione, senza leggere


def test_inventario_e01_sniff_mime_senza_hash(monkeypatch):
    """Con con_hash=False e sniff_mime=True: sniffing leggero dei primi KB senza hashing completo."""
    _serve()

    def boom_hash(*a, **k):
        raise AssertionError("con con_hash=False non bisogna calcolare l'hash")

    sniffs = []
    orig_rileva = e01_reader.rileva_tipo

    def spy_rileva(buf, *a, **k):
        sniffs.append(len(buf))
        return orig_rileva(buf, *a, **k)

    monkeypatch.setattr(e01_reader, "calculate_hash", boom_hash)
    monkeypatch.setattr(e01_reader, "rileva_tipo", spy_rileva)
    voci, _ = e01_reader.inventario_e01(IMG, con_hash=False, sniff_mime=True)
    file_voci = [v for v in voci if v["tipo_voce"] == "file"]
    assert file_voci
    assert all(v["hash"] is None for v in file_voci)
    assert sniffs and max(sniffs) <= 8192


def test_inventario_e01_veloce_non_stampa_per_file(capsys):
    """Modalità veloce: niente una-riga-per-file su stdout (su un disco con 1M di file, le print
    sono di per sé un collo di bottiglia)."""
    _serve()
    e01_reader.inventario_e01(IMG, con_hash=False)
    out = capsys.readouterr().out
    assert "FILE " not in out and "DIR " not in out
