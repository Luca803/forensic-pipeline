"""
F2 (opzione A) - Il recupero cancellati e' una FASE IN CODA (PipelinePhase.DELETED), dopo EXPORT.

I cancellati sono il canale lento e "scartabile": i contenuti (testo/media/...) e l'export devono
essere pronti PRIMA. Prova distintiva: con `extract_deleted_sqlite=True` e `auto_export=True`,
l'export (`documenti.jsonl`) NON contiene i `record_cancellato` (sono prodotti dopo), mentre il caso
ssì (il recupero funziona comunque). Stesso thread: nessuna concorrenza sul DB del caso.
"""
import glob
import json
import sqlite3

from tir_tes import ForensicsClient, JobState, PipelineConfig, SearchFilters


def _db_con_cancellati(path):
    con = sqlite3.connect(path)
    con.execute("PRAGMA secure_delete=OFF")
    con.execute("CREATE TABLE note(id INTEGER, testo TEXT)")
    con.executemany("INSERT INTO note VALUES (?, ?)",
                    [(i, f"nota numero {i} con contenuto abbastanza lungo da occupare spazio")
                     for i in range(1000)])
    con.commit()
    con.execute("DELETE FROM note WHERE id < 950")      # libera pagine -> cancellati recuperabili
    con.commit(); con.close()


def test_cancellati_in_coda_dopo_export(tmp_path):
    inp = tmp_path / "ev"
    inp.mkdir()
    (inp / "contratto.txt").write_text("contenuto riservato del documento", encoding="utf-8")
    _db_con_cancellati(inp / "note.db")

    client = ForensicsClient(tmp_path / "cases")
    case = client.create_case("Opzione A", case_id="opz-a")
    cfg = PipelineConfig(extract_document_text=True, extract_app_dbs=False,
                         extract_deleted_sqlite=True, auto_export=True, max_workers=1)
    job = client.start_pipeline(case.case_id, str(inp), cfg)
    done = client.wait_for_job(case.case_id, job.job_id, timeout=60)
    assert done.state == JobState.COMPLETED, done.last_error

    # 1) il recupero cancellati ha funzionato (nella fase DELETED, in coda)
    canc = client.search_records(case.case_id,
                                 filters=SearchFilters(tipo_record="record_cancellato"), limit=5)
    assert canc.total > 0, "nessun record cancellato recuperato"

    # 2) l'export c'e' ed e' stato prodotto PRIMA dei cancellati -> NON li contiene, ma ha i contenuti
    jsonl = glob.glob(str(tmp_path / "cases" / "**" / "exports" / "**" / "documenti.jsonl"),
                      recursive=True)
    assert jsonl, "export (documenti.jsonl) non trovato"
    tipi = set()
    with open(jsonl[0], encoding="utf-8") as fh:
        for riga in fh:
            riga = riga.strip()
            if riga:
                tipi.add(json.loads(riga).get("tipo"))   # top-level: 'file' | 'testo' | 'record_cancellato' | ...
    assert "record_cancellato" not in tipi, "l'export NON deve contenere i cancellati (girano dopo)"
    assert "testo" in tipi, "l'export deve contenere i contenuti (testo del documento)"
