'''
Asse C - utilità condivise dai parser di artefatti (apertura immagine, partizione, lettura).
Così i parser non ripetono la stessa logica e l'orchestratore apre l'immagine UNA volta e passa
il file system già aperto a ciascun `analizza(fs)`.
'''
from contextlib import contextmanager
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "..", "e01_readers"))
sys.path.insert(0, os.path.join(_here, "..", "common"))
from helpers import open_e01
from forense_io import FileSizeLimitError, get_max_file_bytes, log_forense, open_sqlite_readonly, safe_tempdir
import pytsk3

_open_sqlite_ro_local = open_sqlite_readonly
_log = log_forense("artefatti.comune")


def _block_size_vol(vol):
    """Dimensione settore del volume (512 per dischi standard, 4096 per dischi 4Kn)."""
    try:
        bs = int(getattr(vol.info, "block_size", 0) or 0)
        return bs if bs >= 512 else 512
    except Exception:
        return 512


def _ha_windows(fs):
    """Vero se la partizione contiene la cartella di sistema Windows (NTFS è case-insensitive)."""
    try:
        fs.open_dir("/Windows")
        return True
    except OSError:
        return False


def trova_ntfs(img):
    """(fs, offset) della partizione di SISTEMA: su un disco multi-partizione (Windows moderno)
    preferisce quella con /Windows, poi la più grande leggibile, infine l'offset 0.
    La vecchia logica "prima leggibile" prendeva per errore la System Reserved / recovery."""
    candidati = []
    try:
        vol = pytsk3.Volume_Info(img)
        bs = _block_size_vol(vol)
        for p in vol:
            if p.len < 2048:
                continue
            off = p.start * bs
            try:
                fs = pytsk3.FS_Info(img, offset=off)
            except OSError:
                continue
            candidati.append((p.len, off, fs))
    except OSError:
        pass
    for _, off, fs in candidati:                 # 1) la partizione con /Windows
        if _ha_windows(fs):
            return fs, off
    if candidati:                                # 2) la leggibile più grande (es. unica partizione)
        _, off, fs = max(candidati, key=lambda x: x[0])
        return fs, off
    return pytsk3.FS_Info(img), 0                # 3) immagine senza tabella: offset 0


def apri_immagine(percorso):
    """Apre l'immagine E01 e la partizione principale. Restituisce (img, fs, offset)."""
    img = open_e01(percorso)
    fs, offset = trova_ntfs(img)
    return img, fs, offset


def _descrivi_part(p):
    """Descrizione testuale della partizione dalla tabella (es. 'NTFS / exFAT'), se c'è."""
    try:
        return (p.desc or b"").decode("utf-8", "replace").strip()
    except Exception:
        return ""


def partizioni(img):
    """TUTTE le partizioni con un file system leggibile: lista di dict
    {offset, dimensione, fs, descr, sistema} ('sistema' = contiene /Windows).
    Se il disco non ha tabella delle partizioni, un'unica voce all'offset 0.

    Diversa da trova_ntfs(), che sceglie SOLO la partizione di sistema: qui le
    restituiamo tutte, perché un disco multi-volume (C:, D:, un secondo Windows,
    un disco esterno acquisito insieme) può avere artefatti su OGNI partizione —
    p.es. ogni volume NTFS ha il suo $Recycle.Bin e i suoi file cancellati."""
    trovate, visti = [], set()
    try:
        vol = pytsk3.Volume_Info(img)
        bs = _block_size_vol(vol)
        for p in vol:
            if p.len < 2048:                       # salta meta-voci (tabella, gap, extended)
                continue
            off = p.start * bs
            if off in visti:                       # dedup (le logiche dentro l'extended si ripetono)
                continue
            try:
                fs = pytsk3.FS_Info(img, offset=off)
            except OSError:                        # non è un file system (unalloc, swap, ...)
                continue
            visti.add(off)
            trovate.append({"offset": off, "dimensione": p.len * bs, "block_size": bs, "fs": fs,
                            "descr": _descrivi_part(p), "sistema": _ha_windows(fs)})
    except OSError:
        pass
    if not trovate:                                # immagine senza tabella: un unico fs all'inizio
        try:
            fs = pytsk3.FS_Info(img)
            try:
                bs_fs = int(getattr(fs.info, "block_size", 0) or 0) or 512
            except Exception:
                bs_fs = 512
            trovate.append({"offset": 0, "dimensione": None, "block_size": bs_fs, "fs": fs,
                            "descr": "(nessuna tabella di partizione)", "sistema": _ha_windows(fs)})
        except OSError:
            pass
    return trovate


def apri_tutte(percorso):
    """Apre l'immagine E01 e restituisce (img, lista di partizioni con fs già aperto).
    L'orchestratore la usa per analizzare OGNI partizione, non solo quella di sistema."""
    img = open_e01(percorso)
    return img, partizioni(img)


def leggi(fs, percorso, max_bytes=None):
    """Byte di un file dato il percorso nel file system (entro `max_bytes`)."""
    v = fs.open(percorso)
    size = int(getattr(v.info.meta, "size", 0) or 0)
    limite = get_max_file_bytes() if max_bytes is None else max_bytes
    if limite and size > limite:
        raise FileSizeLimitError(f"file FS {percorso} ({size} byte) supera il limite ({limite})")
    if size <= 0:
        return b""
    return v.read_random(0, size)


@contextmanager
def apri_hive_con_log(fs, percorso):
    """Estrae un hive del Registro di Windows e gli eventuali transaction log (.LOG1/.LOG2),
    applica il replay tramite `regipy.recovery.apply_transaction_logs` se disponibile/presente,
    e restituisce un `RegistryHive` già chiuso automaticamente alla fine del contesto."""
    from regipy.registry import RegistryHive

    dati = leggi(fs, percorso)
    with safe_tempdir("hive_") as d:
        hive_path = os.path.join(d, "hive.dat")
        with open(hive_path, "wb") as fh:
            fh.write(dati)

        logs_trovati = []
        for suff in (".LOG1", ".LOG2", ".log1", ".log2"):
            try:
                log_bytes = leggi(fs, f"{percorso}{suff}")
            except (OSError, FileSizeLimitError):
                continue
            if not log_bytes:
                continue
            log_path = os.path.join(d, f"hive{suff.lower()}")
            if any(p == log_path for p in logs_trovati):
                continue
            with open(log_path, "wb") as fh:
                fh.write(log_bytes)
            logs_trovati.append(log_path)

        target_path = hive_path
        if logs_trovati:
            try:
                from regipy.recovery import apply_transaction_logs

                restored_path = os.path.join(d, "hive.restored")
                primary = logs_trovati[0]
                secondary = logs_trovati[1] if len(logs_trovati) > 1 else None
                out_path, recovered_cnt = apply_transaction_logs(
                    hive_path, primary, secondary_log_path=secondary, restored_hive_path=restored_path
                )
                if out_path and os.path.isfile(out_path):
                    target_path = out_path
                _log.debug("replay transaction log su %s: %d pagine recuperate", percorso, recovered_cnt)
            except Exception as exc:
                _log.warning("replay transaction log non applicato su %s: %s", percorso, exc)
                target_path = hive_path

        hive = RegistryHive(target_path)
        try:
            yield hive
        finally:
            for attr in ("_stream", "file_handle", "_fh"):
                st = getattr(hive, attr, None)
                if st is not None and hasattr(st, "close"):
                    try:
                        st.close()
                    except Exception:
                        pass


def prima_cartella(fs, candidati):
    """Primo percorso-cartella esistente tra i candidati (None se nessuno)."""
    for c in candidati:
        try:
            fs.open_dir(c)
            return c
        except OSError:
            continue
    return None


def nomi_in(fs, cartella, suffisso=None):
    """Nomi (deduplicati, NTFS è case-insensitive) dei file in una cartella, opz. per suffisso."""
    try:
        d = fs.open_dir(cartella)
    except OSError:
        return []
    out = set()
    for e in d:
        nome = e.info.name.name.decode("utf-8", "replace")
        if suffisso is None or nome.lower().endswith(suffisso):
            out.add(nome)
    return sorted(out)
