'''
CLI del motore: `python -m app.motore <comando>`. Rende il motore usabile e testabile senza UI.
Comandi:
  scopri <percorso>                           elenca le evidenze riconosciute
  inventario <percorso> [--password P]        conta le voci di ogni evidenza gestita
  estrai <percorso> --caso DIR [--estrattori ...] [--password P]
  cerca --caso DIR [--testo T] [--tipo TIPO_RECORD]
  esporta <caso_dir> --out DIR [--struttura] [--contenuto] [--solo-utili]
'''
import os
import argparse

from .facciata import Facciata
from .caso import Caso


def main(argv=None):
    ap = argparse.ArgumentParser(prog="app.motore", description="Motore forense (senza UI).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scopri"); s.add_argument("percorso")
    i = sub.add_parser("inventario"); i.add_argument("percorso"); i.add_argument("--password")
    e = sub.add_parser("estrai")
    e.add_argument("percorso"); e.add_argument("--caso", required=True)
    e.add_argument("--estrattori", nargs="*"); e.add_argument("--password")
    c = sub.add_parser("cerca")
    c.add_argument("--caso", required=True); c.add_argument("--testo"); c.add_argument("--tipo")
    x = sub.add_parser("esporta")
    x.add_argument("caso_dir"); x.add_argument("--out", required=True)
    x.add_argument("--struttura", action="store_true"); x.add_argument("--contenuto", action="store_true")
    x.add_argument("--solo-utili", action="store_true")

    a = ap.parse_args(argv)
    f = Facciata()

    if a.cmd == "scopri":
        for ev in f.scopri(a.percorso):
            print(f"{ev.formato:<16} gestito={ev.gestito} cifrato={ev.cifrato} "
                  f"adattatore={ev.adattatore}  {ev.percorso}")

    elif a.cmd == "inventario":
        for ev in f.scopri(a.percorso):
            if not ev.gestito:
                print(f"[non gestito] {ev.formato}  ({ev.motivo})  {ev.percorso}")
                continue
            voci = f.inventario(ev, a.password)
            print(f"[{ev.formato}] {len(voci)} voci  ({ev.percorso})")

    elif a.cmd == "estrai":
        caso = Caso.crea(a.caso, os.path.basename(a.caso.rstrip("/")))
        for ev in f.scopri(a.percorso):
            if not ev.gestito:
                continue
            voci = f.inventario(ev, a.password)
            opz = f.estraibili(ev, voci)
            nomi = [n for n in (a.estrattori or list(opz)) if n in opz]
            if not nomi:
                continue
            lav = f.estrai([{"evidenza": ev, "estrattori": nomi, "voci": voci, "password": a.password}],
                           caso=caso).attendi()
            print(f"[{ev.formato}] {ev.percorso}")
            print(f"    copertura: {lav.copertura}" + (f"  (errore: {lav.errore})" if lav.errore else ""))
        caso.chiudi()
        print(f"Caso salvato in {a.caso}")

    elif a.cmd == "cerca":
        d = Caso.apri(a.caso)
        filtri = {"tipo_record": a.tipo} if a.tipo else None
        ris = d.query(filtri, a.testo)
        print(f"{len(ris)} record")
        for r in ris[:20]:
            print(f"  {r['tipo_record']:<16} {(r.get('dati_json') or '')[:100]}")

    elif a.cmd == "esporta":
        from .esporta import esporta_caso
        d = Caso.apri(a.caso_dir)
        struttura = a.struttura or not a.contenuto      # nessuna flag di cosa -> entrambe
        contenuto = a.contenuto or not a.struttura
        man = esporta_caso(d, a.out, struttura=struttura, contenuto=contenuto, solo_utili=a.solo_utili)
        print(f"Export in {a.out}")
        print(f"    conteggi: {man['conteggi']}")


if __name__ == "__main__":
    main()
