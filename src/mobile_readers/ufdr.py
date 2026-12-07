'''
A7 - Lettore di un UFDR (Cellebrite). Un UFDR è uno ZIP con:
  - report.xml : gli artefatti GIÀ DECODIFICATI da Cellebrite (chat, messaggi, contatti, email...),
                 come elementi <model type="..."> con campi <field name="...">valore;
  - files/     : i file veri (immagini, audio, documenti) estratti dal telefono.
È il percorso più corto: il lavoro difficile (decodificare i database delle app) l'ha già fatto
il software commerciale. Qui mostriamo la struttura dei file e un RIEPILOGO dei dati decodificati.
Dipendenze: zipfile e xml.etree (standard).
'''
import collections
import datetime
import io
import json
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from albero import stampa_albero   # visualizzatore condiviso (src/common/albero.py)
from classifica_utilita import applica_utilita, conteggio_utilita   # A11
from forense_io import log_forense
import tempi   # serializzazione timestamp centralizzata (precisione sub-secondo)
from tipo_file import mime_e_categoria   # A11 inc.2: tipo vero dai byte (firma), non dall'estensione

_log = log_forense("ufdr")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")

UFDR = os.path.join(TEST_DATA_DIR, "05_mobile", "ufdr_autopsy_udfr", "test.ufdr")


def nome_locale(tag):
    """Toglie il namespace Cellebrite dal nome del tag: '{http://...}model' -> 'model'."""
    return tag.rsplit("}", 1)[-1]


def _zip_dt_iso(dt_tuple):
    try:
        return tempi.iso_utc(datetime.datetime(*dt_tuple, tzinfo=datetime.timezone.utc))
    except (TypeError, ValueError):
        return None


def voci_dai_file(zip_ufdr):
    """Albero dei file contenuti nell'UFDR (la cartella files/), con il tipo vero dai primi byte."""
    voci = []
    for i in zip_ufdr.infolist():
        iso_m = _zip_dt_iso(getattr(i, "date_time", None))
        v = {"percorso": i.filename.rstrip("/"),
             "tipo": "cartella" if i.is_dir() else "file",
             "dimensione": None if i.is_dir() else i.file_size,
             "date": {"modifica": iso_m} if iso_m else {}}
        if v["tipo"] == "file":
            v["sorgente"] = {"tipo": "zip", "membro": i.filename}   # A11 inc.3: come rileggere i byte
            if v["dimensione"]:
                try:
                    with zip_ufdr.open(i) as f:
                        v["mime"], v["categoria"] = mime_e_categoria(f.read(8192))
                except Exception as e:
                    _log.debug("sniff MIME UFDR %r fallito: %s", i.filename, e)
        voci.append(v)
    return voci


def analizza_report(xml_source):
    """
    Scorre report.xml in streaming da stream binario o bytes (iterparse + clear(): O(1) RAM).
    Restituisce: info del caso, conteggio dei model per tipo, e un messaggio di esempio.
    """
    info_caso = {}
    conteggio = collections.Counter()
    esempio = None
    stream = io.BytesIO(xml_source) if isinstance(xml_source, (bytes, bytearray)) else xml_source
    root = None
    in_model = 0
    for event, el in ET.iterparse(stream, events=("start", "end")):
        tag = nome_locale(el.tag)
        if event == "start":
            if root is None:
                root = el
            if tag == "model":
                in_model += 1
            continue
        if tag == "model":
            conteggio[el.get("type")] += 1
            if esempio is None and el.get("type") in ("InstantMessage", "Chat", "Email"):
                esempio = campi_del_model(el)
            in_model = max(0, in_model - 1)
            el.clear()
            if root is not None and in_model == 0:
                root.clear()
        elif tag == "field" and el.get("isSystem") == "True":      # i campi del caso
            ft = el.get("fieldType")
            if ft and ft != "None" and el.text:
                info_caso[ft] = el.text.strip()
            if in_model == 0:
                el.clear()
        elif in_model == 0 and el is not root:
            el.clear()
    return info_caso, conteggio, esempio


def campi_del_model(model):
    """Estrae i campi (nome -> valore testuale/lista) di un `<model>`, inclusi nested `<modelField>`."""
    campi = {}
    for figlio in model:
        t = nome_locale(figlio.tag)
        nome = figlio.get("name")
        if not nome:
            continue
        if t == "field":
            valore = figlio.find("{*}value")
            txt = (valore.text if valore is not None else figlio.text) or ""
            txt = txt.strip()
            if txt:
                campi[nome] = txt
        elif t == "multiField":
            vals = []
            for v in figlio.findall("{*}value"):
                if v.text and v.text.strip():
                    vals.append(v.text.strip())
            if vals:
                campi[nome] = vals
        elif t == "modelField":
            sub_models = [campi_del_model(sm) for sm in figlio.findall("{*}model")]
            sub_models = [s for s in sub_models if s]
            if len(sub_models) == 1:
                campi[nome] = sub_models[0]
            elif sub_models:
                campi[nome] = sub_models
    return campi


def itera_modelli(xml_source):
    """Generatore streaming O(1) RAM: produce `(model_type, campi_dict)` per ogni `<model>`
    di secondo livello in `report.xml`, liberando gli elementi XML subito dopo il parsing."""
    stream = io.BytesIO(xml_source) if isinstance(xml_source, (bytes, bytearray)) else xml_source
    root = None
    in_model = 0
    for event, el in ET.iterparse(stream, events=("start", "end")):
        tag = nome_locale(el.tag)
        if event == "start":
            if root is None:
                root = el
            if tag == "model":
                in_model += 1
            continue
        if tag == "model":
            in_model = max(0, in_model - 1)
            if in_model == 0:
                mtype = el.get("type")
                if mtype:
                    campi = campi_del_model(el)
                    if campi:
                        yield mtype, campi
                el.clear()
                if root is not None:
                    root.clear()
        elif in_model == 0 and el is not root:
            el.clear()


def main():
    print(f"UFDR: {UFDR}")
    with zipfile.ZipFile(UFDR) as z:
        if "report.xml" not in z.namelist():
            print("  Manca report.xml: non sembra un UFDR. Esco.")
            raise SystemExit

        # 1) struttura dei file estratti
        voci = voci_dai_file(z)
        applica_utilita(voci)                                 # A11
        conteggi = {t: sum(1 for v in voci if v["tipo"] == t) for t in ("file", "cartella")}
        print(f"  file nell'archivio: {conteggi}")
        print(f"  per utilità: {conteggio_utilita(voci)}")
        print("\nStruttura dei file (files/):")
        stampa_albero(voci, max_figli=20)

        # 2) dati già decodificati da Cellebrite (streaming da zip)
        with z.open("report.xml") as xf:
            info_caso, conteggio_model, esempio = analizza_report(xf)
    print("\nInformazioni del caso (da report.xml):")
    for k, v in info_caso.items():
        print(f"  {k}: {v}")
    print("\nArtefatti decodificati (model per tipo):")
    for tipo, n in conteggio_model.most_common():
        print(f"  {n:>4}  {tipo}")
    if esempio:
        print("\nEsempio di artefatto decodificato (chat/messaggio):")
        for k, v in esempio.items():
            print(f"  {k}: {v}")

    # 3) salvataggio
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    percorso_out = os.path.join(OUTPUT_DIR, "ufdr_inventario.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as f:
        for v in voci:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    riepilogo_out = os.path.join(OUTPUT_DIR, "ufdr_decodificati.json")
    with open(riepilogo_out, "w", encoding="utf-8") as f:
        json.dump({"caso": info_caso, "model_per_tipo": dict(conteggio_model)}, f, ensure_ascii=False, indent=2)
    print(f"\nScritte {len(voci)} voci in {percorso_out}")
    print(f"Riepilogo artefatti in {riepilogo_out}")


if __name__ == "__main__":
    main()
