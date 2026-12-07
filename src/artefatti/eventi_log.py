#!/usr/bin/env python3
'''
Asse C - Parser degli Event Log di Windows (artefatto "cosa ha fatto il sistema e l'utente").

Legge i log degli eventi DENTRO un'immagine E01 e ne estrae gli eventi. Gestisce i due
formati storici:
  - .Evt  (Windows XP / 2003)  -> libreria pyevt
  - .evtx (Windows Vista+)     -> libreria pyevtx
Per ogni evento estrae: numero, EventID, tipo (errore/avviso/info/audit), sorgente,
computer, data, SID dell'utente e le "stringhe" (gli inserti: utenti, IP, percorsi...).

Nota onesta: il MESSAGGIO testuale completo di un evento è costruito a runtime da Windows
unendo un template (nelle message DLL del provider) con le stringhe. Le message DLL non
stanno in libevt/libevtx: qui si estraggono EventID + sorgente + stringhe, che nella maggior
parte dei casi contengono già l'informazione utile (chi, cosa, quando).

Uso:  poetry run python3 eventi_log.py [--immagine <percorso E01>]
Output: output/eventi_log.jsonl (un evento per riga) + output/riepilogo_eventi_log.json
'''
import os
import sys
import io
import json
import argparse
from collections import Counter

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
sys.path.insert(0, os.path.join(_here, "..", "e01_readers"))
from helpers import open_e01, unix_to_iso   # riuso: apertura E01 (pyewf+pytsk3)
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
import pyevt
import pyevtx

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

# Immagine di default: Windows XP reale (M57 Jean).
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

# Dove stanno gli event log: XP/2003 in system32/config (.Evt), Vista+ in winevt/Logs (.evtx).
DIR_LOG = [
    ("/WINDOWS/system32/config", ".evt"),
    ("/Windows/System32/config", ".evt"),
    ("/Windows/System32/winevt/Logs", ".evtx"),
]

# event_type di Windows (campo a bit)
TIPO_EVENTO = {1: "errore", 2: "avviso", 4: "informazione", 8: "audit_success", 16: "audit_failure"}


def iso_da_datetime(dt):
    """datetime (o None) -> ISO 8601 UTC."""
    return tempi.iso_utc(dt) if dt else None


trova_ntfs = comune.trova_ntfs


def trova_log(fs):
    """Cerca i file di log degli eventi. Restituisce lista di (percorso, formato).
    NTFS è case-insensitive: /WINDOWS e /Windows sono lo stesso dir -> si deduplica per
    percorso minuscolo, per non leggere lo stesso log due volte."""
    trovati, visti = [], set()
    for cartella, formato in DIR_LOG:
        try:
            d = fs.open_dir(cartella)
        except OSError:
            continue
        for voce in d:
            nome = voce.info.name.name.decode("utf-8", "replace")
            percorso = f"{cartella}/{nome}"
            if nome.lower().endswith(formato) and percorso.lower() not in visti:
                visti.add(percorso.lower())
                trovati.append((percorso, formato))
    return trovati


def leggi(fs, percorso):
    """Byte di un file dato il percorso nel file system."""
    v = fs.open(percorso)
    return v.read_random(0, v.info.meta.size)


def _conta(f, attr):
    """Numero di record di un gruppo, 0 se la proprietà stessa solleva.
    Serve perché su un .evtx recuperato da Win10 l'enumerazione dei record 'recovered'
    può fallire: così non perdiamo comunque i record normali dello stesso file."""
    try:
        return getattr(f, attr)
    except Exception:
        return 0


def _stringhe(r):
    """Inserti (stringhe) di un record, saltando i singoli illeggibili."""
    out = []
    for i in range(r.number_of_strings):
        try:
            out.append(r.get_string(i))
        except Exception:
            out.append(None)
    return out


def _ins(stringhe, i):
    """Inserto i-esimo (stringa) di un record, '?' se mancante/vuoto. Non solleva mai."""
    try:
        v = stringhe[i]
    except Exception:
        v = None
    return v if v not in (None, "") else "?"


# F9c: template leggibili per i (sorgente, event_id) Windows piu' frequenti. Ogni voce:
# (sottostringa attesa nella sorgente, funzione che compone il testo dagli inserti 'stringhe').
# Gli indici seguono il layout standard degli inserti del provider. Fallback generico per il resto.
_TEMPLATE_EVENTI = {
    4624: ("Security", lambda s: f"Accesso riuscito: {_ins(s, 6)}\\{_ins(s, 5)} (tipo logon {_ins(s, 8)})"),
    4625: ("Security", lambda s: f"Accesso FALLITO: {_ins(s, 6)}\\{_ins(s, 5)} (tipo logon {_ins(s, 10)})"),
    4634: ("Security", lambda s: f"Logoff: {_ins(s, 2)}\\{_ins(s, 1)}"),
    4647: ("Security", lambda s: f"Logoff avviato dall'utente: {_ins(s, 2)}\\{_ins(s, 1)}"),
    4648: ("Security", lambda s: f"Accesso con credenziali esplicite come {_ins(s, 5)}"),
    6005: ("EventLog", lambda s: "Avvio del servizio Event Log (tipico avvio del sistema)"),
    6006: ("EventLog", lambda s: "Arresto del servizio Event Log (tipico spegnimento del sistema)"),
    7045: ("Service Control Manager",
           lambda s: f"Nuovo servizio installato: {_ins(s, 0)} ({_ins(s, 1)})"),
}


def messaggio_evento(sorgente, event_id, stringhe):
    """F9c: testo leggibile di un record di event log. Usa un template per i (sorgente, event_id)
    piu' frequenti; se l'event_id non ha template (o la sorgente non combacia) ricade su un
    riassunto generico con i primi inserti. Non solleva mai."""
    src = str(sorgente or "")
    voce = _TEMPLATE_EVENTI.get(event_id)
    if voce and voce[0].lower() in src.lower():
        try:
            return voce[1](list(stringhe or []))
        except Exception:
            pass
    base = f"Evento {event_id} · {src or '?'}"
    inserti = [str(x) for x in (stringhe or []) if x not in (None, "", "-")][:3]
    return base + (" — " + " · ".join(inserti) if inserti else "")


def eventi_da_evt(dati, log):
    """Parsa un .Evt (XP/2003) con pyevt, per indice: un record malformato viene SALTATO
    (non fa abortire il file). Restituisce (eventi, n_saltati)."""
    f = pyevt.file()
    f.open_file_object(io.BytesIO(dati))
    eventi, saltati = [], 0
    try:
        gruppi = ((_conta(f, "number_of_records"), f.get_record, False),
                  (_conta(f, "number_of_recovered_records"), f.get_recovered_record, True))
        for n, get, recuperato in gruppi:
            for i in range(n):
                try:
                    r = get(i)
                    stringhe, eid = _stringhe(r), r.event_identifier & 0xFFFF   # 16 bit bassi = codice evento
                    eventi.append({
                        "log": log,
                        "formato": "evt",
                        "numero": r.identifier,
                        "event_id": eid,
                        "tipo": TIPO_EVENTO.get(r.event_type, r.event_type),
                        "sorgente": r.source_name,
                        "computer": r.computer_name,
                        "sid": r.user_security_identifier,
                        "generato": iso_da_datetime(r.get_creation_time()),
                        "scritto": iso_da_datetime(r.get_written_time()),
                        "stringhe": stringhe,
                        "messaggio": messaggio_evento(r.source_name, eid, stringhe),   # F9c: testo leggibile
                        "recuperato": recuperato,                     # True = record cancellato/recuperato
                        "derivato": True,                             # interpretazione di un artefatto: lead, non prova
                    })
                except Exception as exc:
                    saltati += 1                                      # record illeggibile (tipico tra i 'recuperati')
                    comune._log.debug("record evt illeggibile in %s (#%d): %s", log, i, exc)
    finally:
        f.close()
    return eventi, saltati


def eventi_da_evtx(dati, log):
    """Parsa un .evtx (Vista+) con pyevtx, per indice: un record malformato viene SALTATO
    (su Win10 capita tra i record recuperati). Restituisce (eventi, n_saltati)."""
    f = pyevtx.file()
    f.open_file_object(io.BytesIO(dati))
    eventi, saltati = [], 0
    try:
        gruppi = ((_conta(f, "number_of_records"), f.get_record, False),
                  (_conta(f, "number_of_recovered_records"), f.get_recovered_record, True))
        for n, get, recuperato in gruppi:
            for i in range(n):
                try:
                    r = get(i)
                    stringhe, eid = _stringhe(r), r.event_identifier & 0xFFFF
                    eventi.append({
                        "log": log,
                        "formato": "evtx",
                        "numero": r.identifier,
                        "event_id": eid,
                        "sorgente": r.source_name,
                        "computer": r.computer_name,
                        "scritto": iso_da_datetime(r.get_written_time()),
                        "stringhe": stringhe,
                        "messaggio": messaggio_evento(r.source_name, eid, stringhe),   # F9c: testo leggibile
                        "recuperato": recuperato,
                        "derivato": True,
                    })
                except Exception as exc:
                    saltati += 1
                    comune._log.debug("record evtx illeggibile in %s (#%d): %s", log, i, exc)
    finally:
        f.close()
    return eventi, saltati


def analizza(fs):
    """Trova e parsa tutti gli event log del file system; restituisce la lista di eventi.
    Punto di aggancio per l'orchestratore: riceve il file system GIÀ aperto."""
    eventi, saltati_tot = [], 0
    for percorso, formato in trova_log(fs):
        try:
            dati = comune.leggi(fs, percorso)
            nuovi, saltati = (eventi_da_evt(dati, percorso) if formato == ".evt"
                              else eventi_da_evtx(dati, percorso))
            nota = f"  ({saltati} record illeggibili saltati)" if saltati else ""
            print(f"  {percorso}: {len(nuovi)} eventi{nota}")
            eventi.extend(nuovi)
            saltati_tot += saltati
        except Exception as errore:
            comune._log.warning("errore event log %s: %s", percorso, errore)
            print(f"  {percorso}: ERRORE {type(errore).__name__}: {errore}")
    if saltati_tot:
        print(f"  Totale record saltati (malformati tra i recuperati): {saltati_tot}")
    return eventi


def main():
    ap = argparse.ArgumentParser(description="Estrae gli Event Log di Windows da un'immagine E01.")
    ap.add_argument("--immagine", default=IMMAGINE, help="percorso dell'immagine E01")
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img = open_e01(a.immagine)
    fs, offset = trova_ntfs(img)
    print(f"File system alla partizione offset {offset}")
    eventi = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    percorso_out = os.path.join(OUTPUT_DIR, "eventi_log.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as fout:
        for e in eventi:
            fout.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"\nScritti {len(eventi)} eventi in {percorso_out}")

    # --- riepilogo: cosa raccontano gli eventi ---
    per_tipo = Counter(e.get("tipo") for e in eventi)
    top_id = Counter((e["event_id"], e["sorgente"]) for e in eventi).most_common(12)
    recuperati = sum(1 for e in eventi if e["recuperato"])
    computer = sorted({e["computer"] for e in eventi if e["computer"]})
    date = sorted(e["generato"] or e.get("scritto") for e in eventi if (e.get("generato") or e.get("scritto")))

    print("\nPer tipo:", dict(per_tipo), f"| recuperati (cancellati): {recuperati}")
    print("Computer:", computer)
    if date:
        print(f"Intervallo temporale: {date[0]}  ->  {date[-1]}")
    print("EventID più frequenti (id, sorgente, conteggio):")
    for (eid, src), n in top_id:
        print(f"  {n:>5}  id={eid}  {src}")

    sezioni = {
        "eventi_totali": len(eventi),
        "recuperati": recuperati,
        "per_tipo": dict(per_tipo),
        "computer": computer,
        "intervallo": {"da": date[0] if date else None, "a": date[-1] if date else None},
        "top_event_id": [{"event_id": eid, "sorgente": src, "conteggio": n} for (eid, src), n in top_id],
    }
    with open(os.path.join(OUTPUT_DIR, "riepilogo_eventi_log.json"), "w", encoding="utf-8") as f:
        json.dump(sezioni, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
