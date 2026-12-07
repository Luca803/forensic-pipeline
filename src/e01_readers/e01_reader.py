'''
Fasi F2–F6: apre le evidenze EWF del registro (evidenze.jsonl, prodotto da scopri_evidenze.py)
e produce l'inventario dei file (inventario.jsonl).
'''

from helpers import *
import pyewf
import pytsk3
import json
import os
import sys
import mimetypes
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
from classifica_utilita import classifica_utilita   # A11: utile/scartabile/da_approfondire (src/common/)
from forense_io import log_forense

_log = log_forense("e01_reader")


FUSO_ANALISI = imposta_fuso_analisi("UTC")
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DATA_DIR = os.path.normpath(os.path.join(CURRENT_DIR, "..", "..", "test_data"))   # campioni: <repo>/test_data
OUTPUT_DIR = os.path.join(CURRENT_DIR, "output")                                       # output: accanto agli script
CASO_ID = "test-001"             # in futuro arriverà da un parametro o da un file del caso
VERIFICA_INTEGRITA = True        # F0: ricalcola l'hash del disco e lo confronta con quello di acquisizione (lento su immagini grandi)
VERSIONE_SCRIPT = "0.3"          # da aumentare quando cambia la logica o lo schema del record
ESTRATTORE = descrivi_estrattore("e01_reader.py", VERSIONE_SCRIPT)   # calcolato una volta: stessa data per tutto il lancio



def info_e01(path):
    """Funzione per descrivere i vari segmenti letti"""

    # trova tutti i segmenti (.E01, .E02, ...) a partire dal primo
    segments_list = pyewf.glob(path)

    # definizione dell'oggetto che ci permette di interagire con i segmenti
    handle = pyewf.handle()
    handle.open(segments_list)

    media_size = handle.get_media_size()            # byte del disco originale
    print(f"File: {os.path.basename(path)}")
    print(f"  Segmenti: {[os.path.basename(s) for s in segments_list]}")
    print(f"  Dimensione disco: {media_size} byte ({media_size / 1024**2:.1f} MB)")
    print(f"  Byte per settore: {handle.get_bytes_per_sector()}")
    print(f"  Numero settori:   {handle.get_number_of_sectors()}")

    # hash registrato al momento dell'acquisizione (dizionario)
    for hash_method, value in handle.get_hash_values().items():
        print(f"  Hash {hash_method}: {value}")

    # metadati disponibili
    if handle.get_header_values().items():
        print(f"Metadati:")
    for key, value in handle.get_header_values().items():
        print(f"  {key}: {value}")

    handle.close()


def elenca_partizioni(img):
    """Restituisce la lista degli offset (in byte) delle partizioni con dati."""
    try:
        volume = pytsk3.Volume_Info(img)
    except IOError:
        # nessuna tabella: il file system inizia direttamente al byte 0
        print("  Nessuna tabella delle partizioni -> provo il file system all'offset 0")
        return [0]

    dim_settore = volume.info.block_size          # di solito 512
    offsets = []
    for part in volume:
        descrizione = part.desc.decode("utf-8", "replace")
        print(f"  [{part.addr}] inizio settore {part.start}, lunghezza {part.len}settori, {descrizione}")

        # si prendono solo le partizioni vere (non spazio libero o metadati della tabella)
        if part.flags == pytsk3.TSK_VS_PART_FLAG_ALLOC:
            offsets.append(part.start * dim_settore)

    return offsets


def elenca_radice(img, offset, hash_noti, contesto, risultati, con_hash=True, sniff_mime=True):
    """Elenca la cartella radice di un file system"""
    fs = pytsk3.FS_Info(img, offset=offset)
    tipo_fs = TIPI_FS.get(fs.info.ftype, "sconosciuto")
    contesto["tipo_fs"] = tipo_fs
    contesto["fuso_date_locali"] = FUSO_ANALISI if tipo_fs in FS_CON_ORA_LOCALE else None
    print(f"  File system {tipo_fs} all'offset {offset}:")

    visita(fs.open_dir(path="/"), "/", set(), hash_noti, contesto, risultati,
           con_hash=con_hash, sniff_mime=sniff_mime)


def visita(directory, percorso_padre, visitati, hash_noti, contesto, risultati, livello=0,
           con_hash=True, sniff_mime=True, max_depth=256):
    """Scende in modo iterativo nelle cartelle (incluse quelle cancellate, con protezione da cicli)
    e, per ogni file, decide la destinazione (fase F6)."""
    pila = [(iter(directory), percorso_padre, livello)]
    while pila:
        it, padre, liv = pila[-1]
        try:
            voce = next(it)
        except StopIteration:
            pila.pop()
            continue

        nome = voce.info.name.name.decode("utf-8", "replace")
        if nome in (".", ".."):
            continue

        meta = voce.info.meta
        percorso = padre.rstrip("/") + "/" + nome
        is_dir = meta is not None and meta.type == pytsk3.TSK_FS_META_TYPE_DIR
        cancellato = bool(voce.info.name.flags & pytsk3.TSK_FS_NAME_FLAG_UNALLOC)
        dimensione = meta.size if meta else 0
        modificato = unix_to_utc(meta.mtime) if meta else "-" * 19
        rientro = "  " * liv
        segno_canc = "  (CANCELLATO)" if cancellato else ""

        # --- cartella: la stampo (solo in modalità completa) e ci scendo dentro ---
        if is_dir:
            if con_hash:                             # le print per-nodo sono utili alla CLI, ma su 1M di file sono un costo: solo in modalità completa
                print(f"    {rientro}DIR  {dimensione:>10}  {modificato}  {'':12} {percorso}{segno_canc}")
            risultati.append(crea_record(contesto, percorso, meta, True, cancellato, dimensione, None, None, None))
            if meta is not None and meta.addr not in visitati:
                if liv >= max_depth:
                    _log.warning("profondita' massima (%d) raggiunta su %s", max_depth, percorso)
                else:
                    visitati.add(meta.addr)
                    try:
                        pila.append((iter(voce.as_directory()), percorso, liv + 1))
                    except IOError as e:
                        _log.debug("impossibile aprire cartella %s: %s", percorso, e)
                        if con_hash:
                            print(f"    {rientro}  (impossibile aprire la cartella)")
            continue

        # --- file: smistamento (F6) e tipo reale ---
        hashes = None
        mime = descrizione_tipo = categoria = None
        cifrato = False
        inode = meta.addr if meta else None

        if meta is None:
            destinazione, motivo = "escluso", "voce senza metadati (non recuperabile)"
        elif meta.type == pytsk3.TSK_FS_META_TYPE_LNK:
            destinazione, motivo = "escluso", "collegamento simbolico"
        else:
            destinazione, motivo = classifica_file(nome, dimensione, percorso=percorso, inode=inode)
            if destinazione == "testo":
                try:
                    if con_hash:                     # 2. hash (OPZIONALE: legge tutto il file; serve a deduplica/hash noti/catena di custodia)
                        hashes = calculate_hash(voce)
                        destinazione, motivo = classifica_file(nome, dimensione, hashes, hash_noti, percorso, inode=inode)
                    # 3. cifratura EFS: esiste solo su NTFS (indipendente dall'hash)
                    if destinazione == "testo" and contesto["tipo_fs"] == "NTFS" and cifrato_efs(voce):
                        cifrato = True
                        destinazione = "cifrato"
                        motivo = "cifratura EFS: serve il certificato (chiave privata) dell'utente Windows"
                    if destinazione == "testo":
                        if sniff_mime:
                            mime, descrizione_tipo = rileva_tipo(voce)    # 4. tipo reale DAI BYTE (legge ~8 KB)
                        else:
                            mime = mimetypes.guess_type(nome)[0]          # solo estensione
                        if mime:
                            categoria = categoria_da_mime(mime)

                except IOError as e:
                    _log.debug("errore lettura voce %s: %s", percorso, e)
                    destinazione, motivo = "escluso", "errore di lettura"

        # estensione "nota" ma contenuto irriconoscibile: possibile cifratura o danneggiamento
        estensione = os.path.splitext(nome)[1].lower()
        if categoria == "sconosciuto" and estensione in (".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx"):
            motivo = f"estensione {estensione} ma contenuto non riconosciuto:possibile cifratura (es. EFS) o file danneggiato"

        sha_breve = hashes["sha256"][:12] if hashes else "-" * 12
        etichetta = destinazione.upper()
        if categoria:
            etichetta += f"/{categoria}"
        if motivo:
            etichetta += f": {motivo}"
        if con_hash:                                 # riga per-file: solo in modalità completa (vedi sopra)
            print(f"    {rientro}FILE {dimensione:>10}  {modificato}  {sha_breve}{percorso}{segno_canc}  [{etichetta}]")
            if mime and descrizione_tipo:
                print(f"    {rientro}     tipo: {mime} ({descrizione_tipo[:60]})")

        risultati.append(crea_record(contesto, percorso, meta, False, cancellato, dimensione, hashes, destinazione, motivo, mime, descrizione_tipo, categoria, cifrato=cifrato))


def leggi_file(img, offset, percorso, max_byte=500):
    """Stampa i primi max_byte di un file dato il suo percorso nel file system."""
    fs = pytsk3.FS_Info(img, offset=offset)
    voce = fs.open(percorso)                          # apre per percorso
    dimensione = voce.info.meta.size
    dati = voce.read_random(0, min(dimensione, max_byte))   # (da dove, quanti byte)
    print(f"  --- {percorso} ({dimensione} byte) ---")
    print(dati.decode("utf-8", "replace"))


def crea_record(contesto, percorso, meta, is_dir, cancellato, dimensione, hashes, destinazione, motivo, mime=None, descrizione_tipo=None, categoria=None, cifrato=False, stream=""):
    """Costruisce il dizionario che descrive una voce del file system (prima bozza dello schema F10)."""
    # A11: categoria di utilità, dalle informazioni già calcolate (destinazione, categoria, flag)
    utilita, motivo_utilita = classifica_utilita({
        "percorso": percorso, "dimensione": dimensione,
        "tipo_voce": "cartella" if is_dir else "file",
        "destinazione": destinazione, "motivo": motivo, "categoria": categoria,
        "cancellato": cancellato, "cifrato": cifrato,
    })
    return {
        # --- identità e provenienza (F10) ---
        "id": f'{contesto["evidenza"]}:{contesto["offset_partizione"]}:{meta.addr if meta else "-"}:{stream or ""}:{int(bool(cancellato))}:{percorso}',
        "caso_id": contesto["caso_id"],
        "evidenza": contesto["evidenza"],                 # quale immagine
        "hash_evidenza": contesto["hash_evidenza"],       # MD5 del disco registrato all'acquisizione
        "estrattore": ESTRATTORE,                         # script, versione, librerie, data
        "offset_partizione": contesto["offset_partizione"],
        "percorso": percorso,                             # percorso DENTRO l'immagine
        "inode": meta.addr if meta else None,             # identificativo nel file system
        "tipo_voce": "cartella" if is_dir else "file",
        "dimensione": dimensione,
        "cancellato": cancellato,
        "cifrato": cifrato,
        "date": {                                         # le 4 date MACB
            "modifica":        unix_to_iso(meta.mtime) if meta else None,
            "accesso":         unix_to_iso(meta.atime) if meta else None,
            "cambio_metadati": unix_to_iso(meta.ctime) if meta else None,
            "creazione":       unix_to_iso(meta.crtime) if meta else None,
        },
        "hash": hashes,                                   # md5/sha1/sha256 oppure None
        "destinazione": destinazione,                     # testo / eventi / escluso (None per le cartelle)
        "motivo": motivo,
        "mime": mime,
        "descrizione_tipo": descrizione_tipo,
        "categoria": categoria,
        "utilita": utilita,                               # A11: utile / scartabile / da_approfondire
        "motivo_utilita": motivo_utilita,
        "sorgente": ({"tipo": "e01", "offset": contesto["offset_partizione"], "inode": meta.addr, "size": dimensione}
                     if (meta and not is_dir) else None),  # A11 inc.3: come rileggere i byte di questa voce
        "duplicato_di": None,                             # riempito dopo, da segna_duplicati
        "tipo_fs": contesto["tipo_fs"],
        "fuso_date_locali": contesto["fuso_date_locali"],
    }


def inventario_e01(path, caso_id=CASO_ID, verifica=False, con_hash=True, sniff_mime=True):
    """Apre un'immagine EWF e restituisce (voci, meta). Le voci sono i record F10 di crea_record
    per ogni file/cartella di TUTTE le partizioni; meta ha nome, hash di acquisizione e, se richiesto,
    l'esito della verifica d'integrità (F0). Punto d'ingresso programmatico per la GUI (niente I/O su disco)."""
    img = open_e01(path)
    try:
        nome = os.path.basename(path)
        hash_evidenza = {tipo.lower(): valore for tipo, valore in img.get_hash_values().items()}
        meta = {"evidenza": nome, "hash_evidenza": hash_evidenza}
        if verifica:
            meta["integrita"] = verifica_integrita(img, hash_evidenza)
        risultati, hash_noti = [], {}
        for offset in elenca_partizioni(img):
            contesto = {"caso_id": caso_id, "evidenza": nome, "hash_evidenza": hash_evidenza,
                        "offset_partizione": offset}
            try:
                elenca_radice(img, offset, hash_noti, contesto, risultati,
                              con_hash=con_hash, sniff_mime=sniff_mime)
            except IOError as errore:
                print(f"  Nessun file system all'offset {offset}: {errore}")
        segna_duplicati(risultati)
        return risultati, meta
    finally:
        img.close()


def main():
    evidenze = carica_jsonl(os.path.join(OUTPUT_DIR, "evidenze.jsonl"))
    hash_noti = carica_hash_noti_da_testo(os.path.join(TEST_DATA_DIR, "hash_noti.txt"))
    risultati = []
    evidenze_viste = {}
    evidenze_duplicate = []
    evidenze_non_aperte = []         # E01 danneggiati o con segmenti mancanti: si registrano e si prosegue
    integrita_evidenze = []          # F0: esito della verifica dell'hash per ogni evidenza analizzata

    for evidenza in (e for e in evidenze if e["gestore"] == "e01_reader.py"):
        nome = evidenza["id"]                                      # es. "01_dischi/ntfs1-gen1.E01"
        print(f"Analizzando {nome}...")
        try:
            img = open_e01(os.path.join(TEST_DATA_DIR, nome))
        except (IOError, OSError) as errore:
            # un'evidenza che non si apre non deve fermare l'analisi delle altre
            print(f"  Impossibile aprire {nome}: {errore}")
            evidenze_non_aperte.append({"evidenza": nome, "errore": str(errore)})
            continue
        # hash registrati all'acquisizione, con le chiavi in minuscolo ("MD5" -> "md5") come in "hash" delle voci
        hash_evidenza = {tipo.lower(): valore for tipo, valore in img.get_hash_values().items()}
        chiave = hash_evidenza.get("md5")
        if chiave and chiave in evidenze_viste:
            # stesso contenuto già analizzato: si registra il legame e si salta (nessun file perso: sono identici)
            print(f"  Stesso disco di {evidenze_viste[chiave]} (MD5 {chiave}): non la rianalizzo")
            evidenze_duplicate.append({"evidenza": nome, "duplicato_di": evidenze_viste[chiave], "md5": chiave})
            img.close()
            continue
        if chiave:
            evidenze_viste[chiave] = nome

        # F0: verifica d'integrità (confronto con l'hash registrato all'acquisizione)
        if VERIFICA_INTEGRITA:
            esito = verifica_integrita(img, hash_evidenza)
            dettaglio = f" ({esito['algoritmo']})" if esito.get("algoritmo") else f" ({esito.get('motivo', '')})"
            print(f"  Integrità (F0): {esito['esito']}{dettaglio}")
            integrita_evidenze.append({"evidenza": nome, **esito})

        for offset in elenca_partizioni(img):
            contesto = {"caso_id": CASO_ID, "evidenza": nome, "hash_evidenza": hash_evidenza, "offset_partizione": offset}

            try:
                elenca_radice(img, offset, hash_noti, contesto, risultati)
            except IOError as errore:
                print(f"  Nessun file system riconosciuto all'offset {offset}: {errore}")

        img.close()

    segna_duplicati(risultati)

    cartella_output = OUTPUT_DIR
    os.makedirs(cartella_output, exist_ok=True)
    percorso_out = os.path.join(cartella_output, "inventario.jsonl")
    with open(percorso_out, "w", encoding="utf-8") as f:
        for record in risultati:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")   # una riga = un record

    print(f"\nScritti {len(risultati)} record in {percorso_out}")

    # --- riepilogo di copertura: numeri aggregati invece di leggere i record uno per uno ---
    file_ = [r for r in risultati if r["tipo_voce"] == "file"]
    sezioni = {
        "totale_record": len(risultati),
        "destinazioni": riepilogo(file_, "evidenza", "destinazione", titolo="File per evidenza"),
        "motivi":       riepilogo([r for r in file_ if r["destinazione"] != "testo"], "destinazione", "motivo",
                                  titolo="Perché non sono testo"),
        "tipi":         riepilogo([r for r in file_ if r["destinazione"] == "testo"], "categoria", "mime",
                                  titolo="Tipi dei file testo"),
        "flag":         riepilogo(file_, "cancellato", "cifrato", titolo="Cancellati / cifrati"),
        "utilita":      riepilogo(file_, "utilita", titolo="Voci per utilità (A11)"),
        "file_duplicati": sum(1 for r in file_ if r["duplicato_di"]),   # stesso SHA-256 di un file già visto
        "evidenze_duplicate": evidenze_duplicate,      # stesso disco già analizzato: saltate
        "evidenze_non_aperte": evidenze_non_aperte,    # non apribili: da controllare a mano
        "integrita_evidenze": integrita_evidenze,      # F0: esito del confronto con l'hash di acquisizione
    }
    print(f"\nFile duplicati (stesso SHA-256): {sezioni['file_duplicati']}")
    print(f"Evidenze saltate perché identiche a un'altra: {len(evidenze_duplicate)}")
    for e in evidenze_duplicate:
        print(f"  {e['evidenza']} = {e['duplicato_di']}")
    print(f"Evidenze non aperte: {len(evidenze_non_aperte)}")
    for e in evidenze_non_aperte:
        print(f"  {e['evidenza']}: {e['errore']}")
    if integrita_evidenze:
        print("Integrità (F0):")
        for e in integrita_evidenze:
            print(f"  {e['evidenza']}: {e['esito']}")
    salva_riepilogo(os.path.join(OUTPUT_DIR, "riepilogo_inventario.json"), "e01_reader", ESTRATTORE, sezioni)


if __name__ == "__main__":
    main()
