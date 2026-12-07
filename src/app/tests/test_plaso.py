import json

from app.motore import _percorsi
_percorsi.aggiungi_src()
import plaso_runner  # noqa: E402

from app.motore.estrattori import estrattore  # noqa: E402
from app.motore.modello import Evidenza  # noqa: E402


def _scrivi_jsonl(tmp_path, righe):
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in righe) + "\n", encoding="utf-8")
    return str(p)


def test_eventi_normalizza_json_line(tmp_path):
    """Dal json_line reale di psort (timestamp in microsecondi) a eventi normalizzati con data ISO."""
    righe = [{"__container_type__": "event", "data_type": "fs:stat", "display_name": "EXT:/lost+found",
              "message": "EXT:/lost+found Type: directory", "parser": "filestat",
              "timestamp": 1626962851000000, "timestamp_desc": "Content Modification Time"},
             {"__container_type__": "event", "timestamp": 0, "message": "ignota", "parser": "x"}]
    ev = list(plaso_runner.eventi(_scrivi_jsonl(tmp_path, righe)))
    assert len(ev) == 2
    assert ev[0]["artefatto"] == "evento_plaso"
    assert ev[0]["data"] == "2021-07-22T14:07:31Z"           # microsecondi -> ISO UTC
    assert ev[0]["tipo_tempo"] == "Content Modification Time" and ev[0]["parser"] == "filestat"
    assert ev[0]["origine"] == "EXT:/lost+found"
    assert ev[1]["data"] is None                             # timestamp 0 -> nessuna data


def test_eventi_salta_righe_rotte(tmp_path):
    p = tmp_path / "b.jsonl"
    p.write_text('{"timestamp":1000000,"message":"ok","parser":"p"}\nNON-JSON\n\n', encoding="utf-8")
    ev = list(plaso_runner.eventi(str(p)))
    assert len(ev) == 1 and ev[0]["descrizione"] == "ok"


def test_estrattore_plaso_non_disponibile(monkeypatch):
    """Se Plaso non c'è, l'estrattore non crasha: emette un record 'errore' che spiega come installarlo."""
    monkeypatch.setattr("plaso_runner.disponibilita", lambda: None)
    ev = Evidenza(id="E", percorso="/x.E01", formato="EWF", gestito=True, adattatore="ewf")
    recs = list(estrattore("plaso").estrai(ev, None))
    assert len(recs) == 1 and recs[0].tipo_record == "errore" and "Plaso" in recs[0].dati["errore"]


def test_estrattore_plaso_genera_eventi(monkeypatch, tmp_path):
    """Con Plaso 'disponibile' e una timeline finta, l'estrattore produce record evento_plaso."""
    monkeypatch.setattr("plaso_runner.disponibilita", lambda: ("docker", "img"))
    jsonl = _scrivi_jsonl(tmp_path, [{"timestamp": 1626962851000000, "message": "m",
                                      "parser": "filestat", "timestamp_desc": "mtime"}])
    monkeypatch.setattr("plaso_runner.genera_timeline", lambda img, d, parsers=None: jsonl)
    ev = Evidenza(id="E", percorso="/x.E01", formato="EWF", gestito=True, adattatore="ewf")
    recs = list(estrattore("plaso").estrai(ev, None))
    assert recs and all(r.tipo_record == "evento_plaso" for r in recs)
    assert recs[0].data == "2021-07-22T14:07:31Z" and recs[0].dati["parser"] == "filestat"
