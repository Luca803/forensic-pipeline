"""Adattatore read-only per cartelle con file sciolti e file singoli."""
from __future__ import annotations

import datetime
import hashlib
import os
import stat

from .base import Adattatore, registra
from ..modello import normalizza_voce
from .. import _percorsi

_percorsi.aggiungi_src()
from classifica_utilita import applica_utilita  # noqa: E402
from forense_io import log_forense  # noqa: E402
from tipo_file import mime_e_categoria  # noqa: E402
import tempi  # noqa: E402  (serializzazione timestamp centralizzata, precisione sub-secondo)

_log = log_forense("adattatori.fs_dir")

_DOC_ZIP_EXTS = {
    ".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm",
    ".odt", ".ods", ".odp", ".epub", ".pages", ".numbers", ".key",
}


def _ts_iso(sec) -> str | None:
    if sec is None or sec <= 0:
        return None
    return tempi.da_unix(float(sec))


def _date_da_stat(st) -> dict:
    date = {
        "modifica": _ts_iso(getattr(st, "st_mtime", None)),
        "accesso": _ts_iso(getattr(st, "st_atime", None)),
        "cambio_metadati": _ts_iso(getattr(st, "st_ctime", None)),
    }
    birthtime = getattr(st, "st_birthtime", None)
    if birthtime:
        date["creazione"] = _ts_iso(birthtime)
    return {k: v for k, v in date.items() if v is not None}


def _hash_streaming(percorso: str) -> dict | None:
    h_md5 = hashlib.md5()
    h_sha1 = hashlib.sha1()
    h_sha256 = hashlib.sha256()
    try:
        with open(percorso, "rb") as fh:
            for blk in iter(lambda: fh.read(65536), b""):
                h_md5.update(blk)
                h_sha1.update(blk)
                h_sha256.update(blk)
    except OSError as exc:
        _log.debug("calcolo hash fallito su %s: %s", percorso, exc)
        return None
    return {"md5": h_md5.hexdigest(), "sha1": h_sha1.hexdigest(), "sha256": h_sha256.hexdigest()}


def _e_escluso(real_p: str, excluded_paths: set[str]) -> bool:
    for ex in excluded_paths:
        try:
            if os.path.commonpath([ex, real_p]) == ex:
                return True
        except ValueError:
            continue
    return False


def _voce_da_file(real_p: str, rel_percorso: str, *, con_hash: bool, sniff_mime: bool) -> dict | None:
    try:
        st = os.lstat(real_p)
    except OSError as exc:
        _log.debug("lstat fallito su %s: %s", real_p, exc)
        return None
    if stat.S_ISLNK(st.st_mode):
        return None

    size = int(st.st_size)
    mime = None
    categoria = None
    if sniff_mime and size > 0:
        try:
            with open(real_p, "rb") as fh:
                head = fh.read(8192)
            mime, categoria = mime_e_categoria(head)
            ext = os.path.splitext(real_p)[1].lower()
            if mime in ("application/zip", "application/octet-stream") and ext in _DOC_ZIP_EXTS:
                categoria = "documento"
        except Exception as exc:
            _log.debug("sniff MIME fallito su %s: %s", real_p, exc)

    hashes = _hash_streaming(real_p) if con_hash else None
    return {
        "percorso": rel_percorso,
        "tipo": "file",
        "dimensione": size,
        "date": _date_da_stat(st),
        "mime": mime,
        "categoria": categoria,
        "hash": hashes,
        "sorgente": {"tipo": "file", "path": real_p},
        "extra": {"inode": getattr(st, "st_ino", None)},
    }


class FsDirAdattatore(Adattatore):
    nome = "fs_dir"
    formati = {"cartella (file sciolti)", "file singolo"}

    def inventario(self, evidenza, password=None, con_hash=True, sniff_mime=True, max_depth=256):
        radice = os.path.realpath(evidenza.percorso)
        meta = getattr(evidenza, "meta", None) or {}
        excluded_paths = {os.path.realpath(p) for p in (meta.get("excluded_paths") or []) if p}

        voci = []
        if os.path.isfile(radice):
            v = _voce_da_file(radice, os.path.basename(radice), con_hash=con_hash, sniff_mime=sniff_mime)
            if v is not None:
                voci.append(v)
        elif os.path.isdir(radice):
            visti_dir = set()
            for corrente, sottocartelle, nomi_file in os.walk(radice, followlinks=False):
                real_corr = os.path.realpath(corrente)
                try:
                    if os.path.commonpath([radice, real_corr]) != radice:
                        sottocartelle[:] = []
                        continue
                except ValueError:
                    sottocartelle[:] = []
                    continue

                if real_corr != radice and _e_escluso(real_corr, excluded_paths):
                    sottocartelle[:] = []
                    continue

                rel_dir = os.path.relpath(real_corr, radice)
                depth = 0 if rel_dir == "." else len(rel_dir.split(os.sep))
                if depth >= max_depth:
                    _log.warning("profondita' massima (%d) raggiunta in %s", max_depth, real_corr)
                    sottocartelle[:] = []
                    continue

                try:
                    st_dir = os.lstat(real_corr)
                    dir_key = (st_dir.st_dev, st_dir.st_ino)
                    if dir_key in visti_dir:
                        sottocartelle[:] = []
                        continue
                    visti_dir.add(dir_key)
                except OSError:
                    sottocartelle[:] = []
                    continue

                # Filtra le sottocartelle escluse o che puntano fuori
                kept_dirs = []
                for sd in sorted(sottocartelle):
                    sub_path = os.path.join(corrente, sd)
                    if os.path.islink(sub_path):
                        continue
                    real_sub = os.path.realpath(sub_path)
                    try:
                        if os.path.commonpath([radice, real_sub]) != radice:
                            continue
                    except ValueError:
                        continue
                    if _e_escluso(real_sub, excluded_paths):
                        continue
                    kept_dirs.append(sd)
                    rel_sub = os.path.relpath(real_sub, radice).replace("\\", "/")
                    try:
                        st_sub = os.lstat(real_sub)
                        voci.append({
                            "percorso": rel_sub,
                            "tipo": "cartella",
                            "dimensione": None,
                            "date": _date_da_stat(st_sub),
                        })
                    except OSError:
                        pass
                sottocartelle[:] = kept_dirs

                for nome in sorted(nomi_file):
                    fp = os.path.join(corrente, nome)
                    if os.path.islink(fp):
                        continue
                    real_fp = os.path.realpath(fp)
                    try:
                        if os.path.commonpath([radice, real_fp]) != radice:
                            continue
                    except ValueError:
                        continue
                    if _e_escluso(real_fp, excluded_paths):
                        continue
                    rel_fp = os.path.relpath(real_fp, radice).replace("\\", "/")
                    v = _voce_da_file(real_fp, rel_fp, con_hash=con_hash, sniff_mime=sniff_mime)
                    if v is not None:
                        voci.append(v)

        applica_utilita(voci)
        return [normalizza_voce(d, evidenza.id) for d in voci]

    def contesto(self, evidenza, password=None):
        return {}, lambda: None


registra(FsDirAdattatore())
