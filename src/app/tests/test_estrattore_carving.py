'''
Task 2 — estrattore di evidenza `carving`. Nessuna immagine reale: le cuciture `_apri`/`_partizioni`
e il `carving_runner` sono monkeypatchate; i "file carvati" sono file veri su tmp_path.
'''
from app.motore.estrattori import carving
from app.motore.modello import Evidenza
from common.forense_io import ev_dir_hash


def _ev():
    return Evidenza(id="E1", percorso="/img/disk.E01", formato="EWF", gestito=True, adattatore="ewf")


def test_estrai_senza_strumenti_da_errore(monkeypatch):
    monkeypatch.setattr(carving.carving_runner, "disponibilita", lambda: None)
    recs = list(carving.CarvingEstrattore().estrai(_ev(), caso_dir=None))
    assert len(recs) == 1 and recs[0].tipo_record == "errore"
    assert "foremost" in recs[0].dati["errore"].lower() or "blkls" in recs[0].dati["errore"].lower()


def test_estrai_evidenza_cifrata_da_errore(monkeypatch):
    # Su evidenza cifrata il carving non legge il volume decifrato via blkls (CLI su percorso):
    # deve dare un errore GENTILE ed esplicito, non un risultato vuoto silenzioso (spec §6).
    # Le cuciture sono monkeypatchate così che SENZA il guard uscirebbe un file_carvato: il guard
    # è l'unica causa dell'errore (niente falso verde dal messaggio generico di "non apribile").
    monkeypatch.setattr(carving.carving_runner, "disponibilita", lambda: ("locale", "/usr/bin/foremost"))
    monkeypatch.setattr(carving, "_apri", lambda perc: object())
    monkeypatch.setattr(carving, "_partizioni", lambda img: [{"offset": 0}])
    monkeypatch.setattr(carving.carving_runner, "estrai_non_allocato", lambda im, off, dest: dest)
    monkeypatch.setattr(carving.carving_runner, "carva",
                        lambda u, o, t, tetto: iter([{"tipo": "immagine", "estensione": "jpg",
                                                      "percorso": "/x", "dimensione": 1}]))
    ev = Evidenza(id="E1", percorso="/img/disk.E01", formato="EWF", gestito=True,
                  adattatore="dfvfs", cifrato=True)
    recs = list(carving.CarvingEstrattore().estrai(ev, caso_dir=None))
    assert len(recs) == 1 and recs[0].tipo_record == "errore"      # NON file_carvato
    assert "cifrat" in recs[0].dati["errore"].lower()


def test_estrai_emette_file_carvato_e_salva_byte(monkeypatch, tmp_path):
    monkeypatch.setattr(carving.carving_runner, "disponibilita", lambda: ("locale", "/usr/bin/foremost"))
    monkeypatch.setattr(carving, "_apri", lambda perc: object())
    monkeypatch.setattr(carving, "_partizioni", lambda img: [{"offset": 0}])
    monkeypatch.setattr(carving.carving_runner, "estrai_non_allocato", lambda im, off, dest: dest)
    f = tmp_path / "a.jpg"
    f.write_bytes(b"\xff\xd8\xff" + bytes(20))
    monkeypatch.setattr(carving.carving_runner, "carva",
                        lambda u, o, t, tetto: iter([{"tipo": "immagine", "estensione": "jpg",
                                                      "percorso": str(f), "dimensione": 23}]))
    caso_dir = tmp_path / "x.caso"
    caso_dir.mkdir()
    recs = list(carving.CarvingEstrattore().estrai(_ev(), caso_dir=str(caso_dir)))
    assert len(recs) == 1 and recs[0].tipo_record == "file_carvato"
    d = recs[0].dati
    assert d["estensione"] == "jpg" and d["possibile_falso_positivo"] is True
    assert d["file"] == f"carvati/{ev_dir_hash('E1')}/f00000.jpg"
    assert isinstance(d.get("hash"), str) and len(d["hash"]) == 64
    salvato = caso_dir / d["file"]
    assert salvato.exists() and salvato.read_bytes().startswith(b"\xff\xd8\xff")   # byte copiati nel caso
    assert recs[0].provenienza["percorso"] == d["file"]                           # export userà questo
    assert recs[0].voce_id is None and recs[0].data is None


def test_estrai_rispetta_tetto_complessivo(monkeypatch, tmp_path):
    monkeypatch.setattr(carving.carving_runner, "disponibilita", lambda: ("locale", "/usr/bin/foremost"))
    monkeypatch.setattr(carving, "_apri", lambda perc: object())
    monkeypatch.setattr(carving, "_partizioni", lambda img: [{"offset": 0}])
    monkeypatch.setattr(carving.carving_runner, "estrai_non_allocato", lambda im, off, dest: dest)
    files = []
    for i in range(5):
        p = tmp_path / f"c{i}.png"
        p.write_bytes(b"\x89PNG" + bytes(10))
        files.append({"tipo": "immagine", "estensione": "png", "percorso": str(p), "dimensione": 14})
    monkeypatch.setattr(carving.carving_runner, "carva", lambda u, o, t, tetto: iter(files))
    caso_dir = tmp_path / "x.caso"
    caso_dir.mkdir()
    recs = list(carving.CarvingEstrattore().estrai(_ev(), caso_dir=str(caso_dir), tetto=3))
    assert len(recs) == 3 and all(r.tipo_record == "file_carvato" for r in recs)   # tetto complessivo
