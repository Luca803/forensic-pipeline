#!/usr/bin/env python3
'''
Asse C - Parser del Registro di Windows (artefatto più ricco su "com'era il sistema e chi lo usava").

Legge gli hive DENTRO un'immagine E01 (XP/2003: `system32/config/{software,system,SAM}`) e ne
estrae gli artefatti di maggior valore forense:
  - sistema: versione Windows, service pack, data di installazione, proprietario registrato;
  - computer e fuso orario;
  - utenti locali (SAM) e profili (ProfileList);
  - dispositivi USB collegati (USBSTOR): descrizione + numero di serie;
  - programmi installati (Uninstall);
  - ultimo spegnimento (ShutdownTime).

Libreria: regipy (MIT). Output: output/registro.json (strutturato) + stampa a video.
Uso:  poetry run python3 registro.py [--immagine <E01>]
'''
import os
import sys
import io
import json
import argparse
import tempfile
import datetime

from contextlib import ExitStack
_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
sys.path.insert(0, os.path.join(_here, "..", "e01_readers"))
from helpers import open_e01
import comune
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")
IMMAGINE = os.path.join(TEST_DATA_DIR, "01_dischi", "nps-2008-jean.E01")

DIR_CONFIG = ["/WINDOWS/system32/config", "/Windows/System32/config"]


# ---------- apertura E01 / file system ----------
trova_ntfs = comune.trova_ntfs
leggi = comune.leggi


def trova_config(fs):
    """Prima cartella config esistente."""
    for c in DIR_CONFIG:
        try:
            fs.open_dir(c)
            return c
        except OSError:
            continue
    return None


def leggi(fs, percorso):
    v = fs.open(percorso)
    return v.read_random(0, v.info.meta.size)


def apri_hive(dati):
    """regipy vuole un file: scriviamo i byte dell'hive in un file temporaneo e lo apriamo."""
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".hive")
    try:
        tmp.write(dati)
        tmp.close()
        return RegistryHive(tmp.name), tmp.name
    except Exception:
        os.unlink(tmp.name)
        raise


# ---------- utilità di lettura ----------
def valori(hive, percorso):
    """{nome: valore} dei valori di una chiave (vuoto se la chiave non c'è)."""
    try:
        return {v.name: v.value for v in hive.get_key(percorso).get_values()}
    except Exception:
        return {}


def sottochiavi(hive, percorso):
    """Nomi delle sottochiavi (vuoto se la chiave non c'è)."""
    try:
        return [sk.name for sk in hive.get_key(percorso).iter_subkeys()]
    except Exception:
        return []


def control_set(system):
    """Numero del control set attivo (\\Select\\Current), default 1."""
    try:
        n = system.get_key("\\Select").get_value("Current")
        return f"ControlSet{int(n):03d}"
    except Exception:
        return "ControlSet001"


def iso_unix(secs):
    return tempi.da_unix(secs)


def iso_filetime(dati):
    """FILETIME (8 byte LE, 100ns dal 1601) -> ISO 8601 UTC."""
    try:
        ft = int.from_bytes(dati, "little")
    except (TypeError, ValueError):
        return None
    return tempi.da_filetime(ft) if ft else None


# ---------- estrazione degli artefatti ----------
def usb_collegati(system, cs):
    """Dispositivi USB di massa: descrizione + numero di serie + nome visualizzato."""
    out = []
    base = f"\\{cs}\\Enum\\USBSTOR"
    try:
        for dispositivo in system.get_key(base).iter_subkeys():
            for seriale in dispositivo.iter_subkeys():
                nome = ""
                try:
                    nome = seriale.get_value("FriendlyName") or ""
                except Exception:
                    pass
                out.append({"dispositivo": dispositivo.name, "seriale": seriale.name, "nome": nome})
    except Exception:
        pass
    return out


def programmi_installati(software):
    """DisplayName dei programmi nella chiave Uninstall."""
    out = []
    for base in ("\\Microsoft\\Windows\\CurrentVersion\\Uninstall",
                 "\\Wow6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall"):
        try:
            for sk in software.get_key(base).iter_subkeys():
                try:
                    nome = sk.get_value("DisplayName")
                except Exception:
                    nome = None
                if nome:
                    out.append(nome)
        except Exception:
            pass
    return sorted(set(out))


def profili_utente(software):
    """SID -> percorso del profilo (ProfileList)."""
    out = {}
    base = "\\Microsoft\\Windows NT\\CurrentVersion\\ProfileList"
    try:
        for sk in software.get_key(base).iter_subkeys():
            try:
                out[sk.name] = sk.get_value("ProfileImagePath")
            except Exception:
                pass
    except Exception:
        pass
    return out


def analizza(fs):
    """Legge gli hive dal file system e restituisce il report strutturato del Registro.
    Punto di aggancio per l'orchestratore: riceve il file system GIÀ aperto."""
    cfg = trova_config(fs)
    if not cfg:
        print("  Cartella config del Registro non trovata.")
        return {}
    print(f"Hive in {cfg}")

    with ExitStack() as stack:
        hive = {}
        for nome in ("software", "system", "SAM"):
            try:
                hive[nome] = stack.enter_context(comune.apri_hive_con_log(fs, f"{cfg}/{nome}"))
            except Exception as e:
                comune._log.warning("hive %s/%s non leggibile: %s", cfg, nome, e)
                print(f"  {nome}: non leggibile ({type(e).__name__}: {e})")

        software, system, sam = hive.get("software"), hive.get("system"), hive.get("SAM")
        cs = control_set(system) if system else "ControlSet001"
        report = {"control_set": cs}

        if software:
            v = valori(software, "\\Microsoft\\Windows NT\\CurrentVersion")
            report["sistema"] = {
                "prodotto": v.get("ProductName"),
                "service_pack": v.get("CSDVersion"),
                "build": v.get("CurrentBuildNumber"),
                "installato": iso_unix(v.get("InstallDate")),
                "proprietario": v.get("RegisteredOwner"),
                "organizzazione": v.get("RegisteredOrganization"),
            }
            report["programmi_installati"] = programmi_installati(software)
            report["profili"] = profili_utente(software)

        if system:
            report["computer"] = valori(system, f"\\{cs}\\Control\\ComputerName\\ComputerName").get("ComputerName")
            tz = valori(system, f"\\{cs}\\Control\\TimeZoneInformation")
            report["fuso_orario"] = {"nome": tz.get("StandardName"), "active_bias": tz.get("ActiveTimeBias")}
            sd = valori(system, f"\\{cs}\\Control\\Windows")
            report["ultimo_spegnimento"] = iso_filetime(sd.get("ShutdownTime")) if sd.get("ShutdownTime") else None
            report["usb"] = usb_collegati(system, cs)

        if sam:
            report["utenti"] = sottochiavi(sam, "\\SAM\\Domains\\Account\\Users\\Names")

        return report


def main():
    ap = argparse.ArgumentParser(description="Estrae gli artefatti chiave dal Registro di Windows di un'immagine E01.")
    ap.add_argument("--immagine", default=IMMAGINE)
    a = ap.parse_args()

    print(f"Immagine: {a.immagine}")
    img = open_e01(a.immagine)
    fs, offset = trova_ntfs(img)
    print(f"Registro — partizione offset {offset}")
    report = analizza(fs)
    report["immagine"] = os.path.basename(a.immagine)
    img.close()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "registro.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    # --- stampa ---
    s = report.get("sistema", {})
    print(f"\nSistema: {s.get('prodotto')} {s.get('service_pack')} (build {s.get('build')}), "
          f"installato {s.get('installato')}, proprietario {s.get('proprietario')!r}")
    print(f"Computer: {report.get('computer')}  |  fuso: {report.get('fuso_orario', {}).get('nome')}")
    print(f"Ultimo spegnimento: {report.get('ultimo_spegnimento')}")
    print(f"Utenti locali ({len(report.get('utenti', []))}): {', '.join(report.get('utenti', []))}")
    print(f"USB collegati ({len(report.get('usb', []))}):")
    for u in report.get("usb", []):
        print(f"  - {u['dispositivo']}  seriale={u['seriale']}  {u['nome']}")
    print(f"Programmi installati: {len(report.get('programmi_installati', []))}")
    for p in report.get("programmi_installati", [])[:10]:
        print(f"  - {p}")
    print(f"\nReport completo in {os.path.join(OUTPUT_DIR, 'registro.json')}")


if __name__ == "__main__":
    main()
