"""
Stima pre-estrazione (ripristino della feature mancante nella SPA). `stima_preview` fa un
inventario-preview (niente estrazione) e conta le voci applicabili per estrattore; `stima_tempi`
calcola la stima CONSERVATIVA (sec_min<=sec_max, >= tempo reale) dai conteggi + config, ricalcolabile
all'istante al variare di estrattori/thread.
"""
import sqlite3

from PIL import Image

from tir_tes import ForensicsClient, PipelineConfig


def _cartella(tmp_path):
    inp = tmp_path / "ev"
    inp.mkdir()
    (inp / "nota.txt").write_text("contenuto del documento " * 20, encoding="utf-8")
    Image.new("RGB", (16, 16), "blue").save(inp / "foto.png")
    con = sqlite3.connect(inp / "dati.db")
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE t(id INTEGER, v TEXT)")
    con.executemany("INSERT INTO t VALUES(?,?)",
                    [(i, f"riga numero {i} con testo abbastanza lungo per occupare spazio") for i in range(600)])
    con.commit()
    con.execute("DELETE FROM t WHERE id < 560")     # pagine libere -> record cancellati
    con.commit(); con.close()
    return str(inp)


def test_stima_preview_conta_le_voci_per_estrattore(tmp_path):
    client = ForensicsClient(tmp_path / "cases")
    cfg = PipelineConfig(extract_document_text=True, extract_app_dbs=True, extract_deleted_sqlite=True)
    counts, evidenze = client.stima_preview(_cartella(tmp_path), cfg)
    assert counts.get("media", 0) >= 1          # foto.png
    assert counts.get("testo", 0) >= 1          # nota.txt
    assert counts.get("cancellati", 0) >= 1     # dati.db ha pagine libere
    assert evidenze and all("formato" in e and "cifrato" in e for e in evidenze)


def test_stima_tempi_conservativa_e_scala_coi_thread(tmp_path):
    client = ForensicsClient(tmp_path / "cases")
    counts = {"media": 1000}
    base = client.stima_tempi(counts, PipelineConfig(max_workers=1))
    multi = client.stima_tempi(counts, PipelineConfig(max_workers=8))
    assert 0 < base["sec_min"] <= base["sec_max"]
    assert base["dominante"] == "media" and base["n_dominante"] == 1000
    assert multi["sec_max"] < base["sec_max"]   # più thread -> stima minore (media parallelizza)


def test_stima_tempi_rispetta_la_selezione(tmp_path):
    client = ForensicsClient(tmp_path / "cases")
    counts = {"cancellati": 500}
    off = client.stima_tempi(counts, PipelineConfig(extract_deleted_sqlite=False))
    on = client.stima_tempi(counts, PipelineConfig(extract_deleted_sqlite=True))
    assert off["sec_max"] == 0                  # deselezionato -> non pesa
    assert on["sec_max"] > 0
