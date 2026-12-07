#!/usr/bin/env python3
'''
Asse C - Parser del browser (artefatto: NAVIGAZIONE e DOWNLOAD dell'utente).

Legge i database dei browser dentro l'immagine, per OGNI utente e profilo:

  Firefox
    - places.sqlite    -> cronologia (URL, titolo, n° visite, ultima visita);
    - downloads.sqlite -> file scaricati (nome, origine, data) [Firefox 3.x].
    Gestisce lo schema vecchio di Firefox 3 (le date delle visite stanno in
    moz_historyvisits, non in moz_places): si fa il JOIN. Date in PRTime (µs dal 1970).

  Chromium (Chrome / Edge / Brave / Chromium)
    - History (tabelle `urls` e `downloads`) -> cronologia + download nello stesso file.
    Le date sono in tempo WebKit (microsecondi dal 1601-01-01 UTC). Si copia anche
    l'eventuale `History-wal` affiancato, per non perdere la cronologia più recente non
    ancora riversata nel file principale.

Librerie: sqlite3 (standard). Output: output/browser.json + stampa.
Uso:  poetry run python3 browser.py [--immagine <E01>]
'''
import os
import sys
import json
import shutil
import argparse
import tempfile
import sqlite3
import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

# dove stanno i profili Firefox: XP e Vista+
BASI_FIREFOX = [
    ("/Documents and Settings", "Application Data/Mozilla/Firefox/Profiles"),   # XP
    ("/Users", "AppData/Roaming/Mozilla/Firefox/Profiles"),                     # Vista+
]

# dove sta la cartella "User Data" dei browser Chromium (dentro ci sono i profili: Default, Profile 1, ...)
BASI_CHROMIUM = [
    ("/Users", "AppData/Local/Google/Chrome/User Data"),                        # Chrome, Vista+
    ("/Users", "AppData/Local/Microsoft/Edge/User Data"),                       # Edge
    ("/Users", "AppData/Local/BraveSoftware/Brave-Browser/User Data"),          # Brave
    ("/Users", "AppData/Local/Chromium/User Data"),                             # Chromium puro
    ("/Documents and Settings", "Local Settings/Application Data/Google/Chrome/User Data"),  # Chrome XP
]


def _marca_chromium(sub):
    """Nome commerciale del browser dal percorso della cartella 'User Data'."""
    if "Edge" in sub:
        return "Edge"
    if "Brave" in sub:
        return "Brave"
    if "/Chromium/" in sub:
        return "Chromium"
    return "Chrome"


def iso_prtime(us):
    """PRTime (microsecondi dal 1970 UTC) -> ISO 8601."""
    return tempi.da_unix(us / 1_000_000) if us else None


def iso_webkit(us):
    """Tempo WebKit/Chrome (microsecondi dal 1601-01-01 UTC) -> ISO 8601."""
    return tempi.da_webkit(us) if us else None


def apri_sqlite(fs, percorso):
    """Legge un SQLite dall'immagine in una tempdir 0o700 e lo apre in sola lettura. Restituisce (con, tempdir)."""
    base = os.path.basename(percorso) or "db.sqlite"
    tmp = tempfile.mkdtemp(prefix="browser_")
    os.chmod(tmp, 0o700)
    db_path = os.path.join(tmp, base)
    try:
        with open(db_path, "wb") as f:
            f.write(comune.leggi(fs, percorso))
        return comune._open_sqlite_ro_local(db_path), tmp
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def apri_sqlite_con_wal(fs, percorso):
    """Come apri_sqlite, ma copia anche i file -wal/-shm affiancati (stesso basename) in una
    cartella temporanea 0o700, così sqlite3 vede pure le modifiche non ancora riversate (WAL).
    Chrome `History` e Firefox `places.sqlite` usano WAL: senza -wal si perdono le visite recenti.
    Restituisce (con, tempdir)."""
    base = os.path.basename(percorso) or "db.sqlite"
    tmp = tempfile.mkdtemp(prefix="browser_wal_")
    os.chmod(tmp, 0o700)
    db_path = os.path.join(tmp, base)
    try:
        with open(db_path, "wb") as f:
            f.write(comune.leggi(fs, percorso))
        for suff in ("-wal", "-shm"):
            try:
                dati_suff = comune.leggi(fs, percorso + suff)
                with open(db_path + suff, "wb") as f:
                    f.write(dati_suff)
            except Exception:
                pass
        return sqlite3.connect(db_path), tmp
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


# ---------------------------------------------------------------- Firefox
def profili_firefox(fs):
    """[(utente, percorso_profilo)] per ogni profilo Firefox trovato."""
    out = []
    for base, sub in BASI_FIREFOX:
        try:
            utenti = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(base)]
        except OSError:
            continue
        for u in utenti:
            if u in (".", ".."):
                continue
            cartella = f"{base}/{u}/{sub}"
            try:
                profili = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(cartella)]
            except OSError:
                continue
            for p in profili:
                if p not in (".", ".."):
                    out.append((u, f"{cartella}/{p}"))
    return out


def cronologia(con):
    """Pagine visitate (Firefox): url, titolo, n° visite, ultima visita (JOIN per compat. FF3)."""
    q = """SELECT p.url, p.title, p.visit_count, MAX(h.visit_date)
           FROM moz_places p JOIN moz_historyvisits h ON h.place_id = p.id
           GROUP BY p.id ORDER BY MAX(h.visit_date) DESC"""
    try:
        return [{"url": u, "titolo": t, "visite": vc, "ultima": iso_prtime(lvd)}
                for u, t, vc, lvd in con.execute(q)]
    except sqlite3.Error:
        return []


def download(con):
    """File scaricati (Firefox 3: moz_downloads)."""
    try:
        return [{"nome": n, "origine": s, "iniziato": iso_prtime(st)}
                for n, s, st in con.execute("SELECT name, source, startTime FROM moz_downloads")]
    except sqlite3.Error:
        return []


def download_firefox_moderno(con):
    """File scaricati (Firefox 20+: places.sqlite -> moz_annos + moz_anno_attributes)."""
    q = """SELECT p.url, attr.name, a.content, a.dateAdded
           FROM moz_annos a
           JOIN moz_anno_attributes attr ON attr.id = a.anno_attribute_id
           JOIN moz_places p ON p.id = a.place_id
           WHERE attr.name IN ('downloads/destinationFileURI', 'downloads/metaData')
           ORDER BY a.dateAdded DESC"""
    try:
        righe = list(con.execute(q))
    except sqlite3.Error:
        return []
    per_url = {}
    for url, attr_name, content, date_added in righe:
        voce = per_url.setdefault(url, {"origine": url, "iniziato": iso_prtime(date_added)})
        if attr_name == "downloads/destinationFileURI" and content:
            percorso = str(content)
            voce["percorso"] = percorso
            voce["nome"] = os.path.basename(percorso.removeprefix("file://"))
        elif attr_name == "downloads/metaData" and content:
            try:
                meta = json.loads(content)
                if meta.get("fileSize") is not None:
                    voce["byte"] = meta.get("fileSize")
                if meta.get("endTime"):
                    voce["finito"] = iso_prtime(int(meta["endTime"]) * 1000)
            except (ValueError, TypeError):
                pass
    return [v for v in per_url.values() if v.get("percorso") or v.get("nome")]


# ---------------------------------------------------------------- Chromium
def profili_chromium(fs):
    """[(utente, browser, percorso_profilo, nome_profilo)] per ogni profilo Chromium con `History`."""
    out = []
    for base, sub in BASI_CHROMIUM:
        marca = _marca_chromium(sub)
        try:
            utenti = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(base)]
        except OSError:
            continue
        for u in utenti:
            if u in (".", ".."):
                continue
            userdata = f"{base}/{u}/{sub}"
            try:
                voci = [e.info.name.name.decode("utf-8", "replace") for e in fs.open_dir(userdata)]
            except OSError:
                continue
            for prof in voci:                        # Default, Profile 1, Guest Profile, ... (e file: Local State)
                if prof in (".", ".."):
                    continue
                percorso = f"{userdata}/{prof}"
                try:
                    fs.open(f"{percorso}/History")   # un profilo è una cartella che contiene History
                except OSError:
                    continue
                out.append((u, marca, percorso, prof))
    return out


def cronologia_chromium(con):
    """Pagine visitate (Chromium): url, titolo, n° visite, ultima visita (WebKit µs)."""
    try:
        return [{"url": u, "titolo": t, "visite": vc, "ultima": iso_webkit(lvt)}
                for u, t, vc, lvt in con.execute(
                    "SELECT url, title, visit_count, last_visit_time FROM urls ORDER BY last_visit_time DESC")]
    except sqlite3.Error:
        return []


def download_chromium(con):
    """File scaricati (Chromium): schema moderno (target_path/tab_url/total_bytes), con fallback al vecchio."""
    moderno = "SELECT target_path, tab_url, start_time, total_bytes FROM downloads ORDER BY start_time DESC"
    try:
        return [{"nome": os.path.basename(tp or ""), "percorso": tp, "origine": url,
                 "iniziato": iso_webkit(st), "byte": tb}
                for tp, url, st, tb in con.execute(moderno)]
    except sqlite3.Error:
        pass
    vecchio = "SELECT full_path, url, start_time FROM downloads ORDER BY start_time DESC"
    try:
        return [{"nome": os.path.basename(fp or ""), "percorso": fp, "origine": url, "iniziato": iso_webkit(st)}
                for fp, url, st in con.execute(vecchio)]
    except sqlite3.Error:
        return []


def analizza(fs):
    """Cronologia e download di ogni profilo Firefox e Chromium (Chrome/Edge/Brave).
    Punto di aggancio per l'orchestratore."""
    out = []
    # --- Firefox: cronologia e download moderni in places.sqlite (con WAL), fallback legacy downloads.sqlite
    for utente, profilo in profili_firefox(fs):
        voce = {"browser": "Firefox", "utente": utente, "profilo": os.path.basename(profilo), "derivato": True,
                "cronologia": [], "download": []}
        con = tmp = None
        try:
            con, tmp = apri_sqlite_con_wal(fs, f"{profilo}/places.sqlite")
            voce["cronologia"] = cronologia(con)
            voce["download"] = download_firefox_moderno(con)
        except Exception as exc:
            comune._log.debug("Firefox places.sqlite %s/%s: %s", utente, voce["profilo"], exc)
        finally:
            if con:
                con.close()
            if tmp and os.path.isdir(tmp):
                shutil.rmtree(tmp, ignore_errors=True)
        # Fallback Firefox 3.x legacy (downloads.sqlite) se moz_annos vuoto
        if not voce["download"]:
            con_dl = tmp_dl = None
            try:
                con_dl, tmp_dl = apri_sqlite(fs, f"{profilo}/downloads.sqlite")
                voce["download"] = download(con_dl)
            except Exception as exc:
                comune._log.debug("Firefox downloads.sqlite %s/%s: %s", utente, voce["profilo"], exc)
            finally:
                if con_dl:
                    con_dl.close()
                if tmp_dl:
                    shutil.rmtree(tmp_dl, ignore_errors=True) if os.path.isdir(tmp_dl) else (
                        os.unlink(tmp_dl) if os.path.exists(tmp_dl) else None
                    )
        print(f"  [Firefox/{utente}] {voce['profilo']}: {len(voce.get('cronologia', []))} pagine, {len(voce.get('download', []))} download")
        out.append(voce)

    # --- Chromium: cronologia e download stanno entrambi nel file `History`
    for utente, marca, profilo, nome_prof in profili_chromium(fs):
        voce = {"browser": marca, "utente": utente, "profilo": nome_prof, "derivato": True,
                "cronologia": [], "download": []}
        con = tmp = None
        try:
            con, tmp = apri_sqlite_con_wal(fs, f"{profilo}/History")
            voce["cronologia"] = cronologia_chromium(con)
            voce["download"] = download_chromium(con)
        except Exception as exc:
            comune._log.warning("Chromium History %s/%s (%s): %s", utente, nome_prof, marca, exc)
        finally:
            if con:
                con.close()
            if tmp and os.path.isdir(tmp):
                shutil.rmtree(tmp, ignore_errors=True)
        print(f"  [{marca}/{utente}] {nome_prof}: {len(voce['cronologia'])} pagine, {len(voce['download'])} download")
        out.append(voce)
    return out


def main():
    ap = argparse.ArgumentParser(description="Estrae la navigazione (Firefox + Chromium) da un'immagine E01.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img, fs, offset = comune.apri_immagine(a.immagine)
    print(f"Browser — partizione offset {offset}")
    record = analizza(fs)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out = os.path.join(OUTPUT_DIR, "browser.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    print(f"\nScritto {out}")
    for v in record:
        print(f"\n[{v.get('browser', '?')}/{v['utente']}] profilo {v['profilo']} — ultime pagine visitate:")
        for c in v.get("cronologia", [])[:8]:
            print(f"  {c['ultima']}  [{c['visite']}x]  {(c['url'] or '')[:70]}")


if __name__ == "__main__":
    main()
