"""Orchestratore a checkpoint della pipeline forense per l'SDK Python."""
from __future__ import annotations

import hashlib
import os
import traceback

from ..motore import _percorsi, riconoscimento
from ..motore.adattatori import adattatore_per
from ..motore.caso import Caso
from ..motore.esporta import esporta_caso
from ..motore.estrattori import estrattore
from ..motore.estrattori.base import errore_record
from ..motore.stima import costo_passo       # F10: modello di costo per la barra pesata
from ..motore.facciata import Facciata
from ..motore.modello import Evidenza, Record
from .jobs import JobController, status_from_row, utc_now_iso, write_job_state_atomic
from .models import JobState, PipelineConfig, PipelinePhase

_percorsi.aggiungi_src()
from forense_io import attacca_log_caso, log_forense  # noqa: E402
from process_control import ProcessCancelledError, bind_process_registry  # noqa: E402

_log = log_forense("sdk.pipeline")
_VOCE_EXTR = ("testo", "media", "cancellati")
_BULK_BYTE_EXTR = ("db_app",)
_EVIDENZA_EXTR = ("email", "ufdr_report", "telegram_desktop", "artefatti_win", "carving", "plaso")


def _risolvi_password(ev: Evidenza, passwords: dict[str, str]) -> str | None:
    if not passwords:
        return None
    base = os.path.basename(ev.percorso.rstrip("/"))
    for k in (ev.id, ev.percorso, base, "*"):
        if k and k in passwords:
            return passwords[k]
    return None


def _hash_file_streaming(percorso: str) -> dict[str, str] | None:
    if not os.path.isfile(percorso):
        return None
    h_md5 = hashlib.md5()
    h_sha256 = hashlib.sha256()
    try:
        with open(percorso, "rb") as fh:
            for blk in iter(lambda: fh.read(1024 * 1024), b""):
                h_md5.update(blk)
                h_sha256.update(blk)
    except OSError:
        return None
    return {"md5": h_md5.hexdigest(), "sha256": h_sha256.hexdigest()}


def _ev_con_meta_sdk(ev: Evidenza, compute_hashes: bool) -> Evidenza:
    meta = dict(getattr(ev, "meta", None) or {})
    meta["_sdk"] = {
        "riconosciuto_da": ev.riconosciuto_da,
        "tipo_voce": ev.tipo_voce,
        "segmenti": list(ev.segmenti or []),
        "mime": ev.mime,
        "descrizione": ev.descrizione,
    }
    if compute_hashes and ev.tipo_voce == "file" and ev.percorso and "source_hash" not in meta:
        targets = ev.segmenti if (ev.segmenti and len(ev.segmenti) > 1) else [ev.percorso]
        seg_hashes = {}
        for t in targets:
            hh = _hash_file_streaming(t)
            if hh:
                seg_hashes[t] = hh
        if seg_hashes:
            meta["source_hashes"] = seg_hashes
            first = next(iter(seg_hashes.values()))
            meta["source_sha256"] = first["sha256"]
    ev.meta = meta
    return ev


def seleziona_estrattori(ev: Evidenza, voci: list, config: PipelineConfig) -> list[str]:
    """Determina gli estrattori applicabili in base a ``PipelineConfig``."""
    scelti: list[str] = []

    if config.extract_document_text:
        est_t = estrattore("testo")
        if est_t and any(est_t.applicabile(v) for v in voci):
            scelti.append("testo")

    est_m = estrattore("media")
    if est_m and any(est_m.applicabile(v) for v in voci):
        scelti.append("media")

    if config.extract_app_dbs:
        est_db = estrattore("db_app")
        if est_db and any(est_db.applicabile(v) for v in voci):
            scelti.append("db_app")
        if any(os.path.basename(str(v.percorso or "")) == "key_datas" for v in voci):
            scelti.append("telegram_desktop")
        if ev.adattatore == "ufdr":
            scelti.append("ufdr_report")

    if config.extract_emails and ev.adattatore == "pst":
        scelti.append("email")

    if config.extract_deleted_sqlite:
        est_c = estrattore("cancellati")
        if est_c and any(est_c.applicabile(v) for v in voci):
            scelti.append("cancellati")

    if config.extract_windows_artifacts and ev.adattatore in ("ewf", "dfvfs"):
        scelti.append("artefatti_win")

    if config.run_carving and ev.adattatore in ("ewf", "dfvfs"):
        scelti.append("carving")

    if config.run_plaso and ev.adattatore in ("ewf", "dfvfs"):
        scelti.append("plaso")

    return scelti


def _conta_unita_estrazione(ev: Evidenza, voci: list, nomi_estr: list[str]) -> int:
    tot = 0
    for nome in nomi_estr:
        if nome in _VOCE_EXTR:
            est = estrattore(nome)
            tot += sum(1 for v in voci if est.applicabile(v))
        else:
            tot += 1
    return tot


def _peso_voce(nome: str, workers: int) -> float:
    """F10: costo stimato (s) di UNA voce per un estrattore per-voce; minimo >0 per non annullare il passo."""
    return max(costo_passo(nome, 1, workers), 0.01)


def _peso_blocco(nome: str, voci: list, workers: int) -> float:
    """F10: costo stimato (s) dell'intero passo di un estrattore bulk/evidenza (contato come 1 item)."""
    if nome == "db_app":
        n = sum(1 for v in voci if estrattore("db_app").applicabile(v))
        return max(costo_passo("db_app", n, workers), 0.1)
    return max(costo_passo(nome, None, workers), 0.1)   # evidenza: SEC_FISSI (plaso/artefatti_win...) o 1.0


def _flush_job(caso: Caso, case_id: str, case_dir: str, row: dict, ctrl: JobController) -> None:
    row["elapsed_seconds"] = ctrl.current_elapsed()
    row["recent_warnings"] = ctrl.warning_handler.snapshot()
    row["updated_at"] = utc_now_iso()
    caso.salva_job(row)
    write_job_state_atomic(case_dir, status_from_row(case_id, row, ctrl))


def esegui_pipeline(
    case_id: str,
    job_id: str,
    case_dir: str,
    config: PipelineConfig,
    passwords: dict[str, str],
    ctrl: JobController,
) -> None:
    """Esegue la pipeline a 4 fasi (DISCOVERY -> INVENTORY -> EXTRACTION -> EXPORT) con checkpoint."""
    caso = Caso.apri(case_dir)
    ctrl.mark_started()
    row = caso.leggi_job(job_id) or {"job_id": job_id, "created_at": utc_now_iso(), "config": config.sanitized_dict()}
    copertura = dict(row.get("coverage") or {})
    fac = Facciata()

    def _bump_cov(nome: str, rec: Record) -> None:
        c = copertura.setdefault(nome, {"ok": 0, "errori": 0, "saltati": 0})
        if rec.tipo_record == "errore":
            c["errori"] += 1
            row["error_count"] = int(row.get("error_count") or 0) + 1
            row["last_error"] = (rec.dati or {}).get("errore") or row.get("last_error")
        elif rec.tipo_record == "saltato":   # fallimento benigno: NON e' un errore reale
            c["saltati"] += 1
        else:
            c["ok"] += 1
        row["coverage"] = copertura

    def _agg_terminazione() -> None:
        row["elapsed_seconds"] = ctrl.finalize_elapsed()
        row["recent_warnings"] = ctrl.warning_handler.snapshot()
        row["coverage"] = copertura
        row["updated_at"] = utc_now_iso()
        if ctrl.stop_event.is_set() or ctrl.proc_registry.is_stopped:
            row["state"] = JobState.STOPPED.value
            row["finished_at"] = row["updated_at"]
        elif ctrl.pause_event.is_set():
            row["state"] = JobState.PAUSED.value
        else:
            row["phase"] = PipelinePhase.DONE.value
            row["state"] = JobState.COMPLETED.value
            row["current_evidence"] = None
            row["current_extractor"] = None
            row["current_item"] = None
            row["finished_at"] = row["updated_at"]
        caso.salva_job(row)
        write_job_state_atomic(case_dir, status_from_row(case_id, row, ctrl))

    with attacca_log_caso(case_dir), bind_process_registry(ctrl.proc_registry):
        try:
            row["state"] = JobState.RUNNING.value
            if not row.get("started_at"):
                row["started_at"] = utc_now_iso()
            row["phase"] = PipelinePhase.DISCOVERY.value
            _flush_job(caso, case_id, case_dir, row, ctrl)

            # -------- Fase 1: DISCOVERY --------
            if not caso.ha_checkpoint(job_id, "discovery"):
                if ctrl.should_stop():
                    _agg_terminazione()
                    return
                _log.info("job=%s phase=DISCOVERY input=%s", job_id, row["input_path"])
                evidenze = riconoscimento.scopri(row["input_path"], includi_file_sciolti=True)
                for ev in evidenze:
                    _ev_con_meta_sdk(ev, config.compute_hashes)
                    caso.aggiungi_evidenza(ev)
                caso.marca_checkpoint(job_id, "discovery")
            else:
                evidenze = caso.leggi_evidenze_modelli()

            gestite = [e for e in evidenze if e.gestito]

            # -------- Fase 2: INVENTORY --------
            row["phase"] = PipelinePhase.INVENTORY.value
            _flush_job(caso, case_id, case_dir, row, ctrl)

            voci_per_ev: dict[str, list] = {}
            tutte_voci = None
            for ev in gestite:
                if ctrl.should_stop():
                    _agg_terminazione()
                    return
                row["current_evidence"] = ev.id
                row["current_extractor"] = "inventario"
                row["current_item"] = ev.percorso
                _flush_job(caso, case_id, case_dir, row, ctrl)

                if caso.ha_checkpoint(job_id, "inventory", evidenza_id=ev.id):
                    if tutte_voci is None:
                        tutte_voci = caso.leggi_voci()
                    voci_per_ev[ev.id] = [v for v in tutte_voci if v.evidenza_id == ev.id]
                    continue

                ad = adattatore_per(ev.adattatore)
                pw = _risolvi_password(ev, passwords)
                if ad is None:
                    voci_per_ev[ev.id] = []
                    caso.marca_checkpoint(job_id, "inventory", evidenza_id=ev.id)
                    continue
                try:
                    voci = ad.inventario(ev, pw, con_hash=config.compute_hashes)
                except Exception as exc:
                    _log.warning("inventario fallito su %s: %s", ev.percorso, exc)
                    rec_err = errore_record(ev, None, "inventario", exc, 0)
                    caso.aggiungi_record([rec_err])
                    _bump_cov("inventario", rec_err)
                    voci = []
                if not getattr(ev, "meta", None) or (
                    ev.adattatore in ("ios", "ios_cifrato", "ewf", "dfvfs", "ffs", "android_ab", "ufdr")
                    and "Dispositivo" not in (ev.meta or {})
                ):
                    try:
                        dev_meta = fac._meta_dispositivo(ev, ad, voci, pw)
                        if dev_meta:
                            meta_merged = dict(ev.meta or {})
                            meta_merged.update(dev_meta)
                            ev.meta = meta_merged
                    except Exception as exc:
                        _log.debug("metadati dispositivo non estratti (%s): %s", ev.percorso, exc)
                caso.aggiungi_evidenza(ev)
                if voci:
                    caso.aggiungi_voci(voci)
                voci_per_ev[ev.id] = voci
                caso.marca_checkpoint(job_id, "inventory", evidenza_id=ev.id)

            # -------- Fase 3: EXTRACTION --------
            row["phase"] = PipelinePhase.EXTRACTION.value
            piani: list[tuple[Evidenza, list, list[str]]] = []
            tot_items = 0
            done_items = 0
            tot_weight = 0.0        # F10: peso stimato (s) di tutto il lavoro e di quello gia' fatto
            done_weight = 0.0
            workers = config.max_workers
            for ev in gestite:
                voci = voci_per_ev.get(ev.id) or []
                nomi_estr = seleziona_estrattori(ev, voci, config)
                piani.append((ev, voci, nomi_estr))
                tot_items += _conta_unita_estrazione(ev, voci, nomi_estr)
                for nome in nomi_estr:
                    if nome in _VOCE_EXTR:
                        done_set = caso.checkpoint_completati(job_id, "voce", ev.id, nome)
                        est = estrattore(nome)
                        applic = [v for v in voci if est.applicabile(v)]
                        pv = _peso_voce(nome, workers)
                        tot_weight += len(applic) * pv
                        n_done = sum(1 for v in applic if v.id in done_set)
                        done_items += n_done
                        done_weight += n_done * pv
                    else:
                        pb = _peso_blocco(nome, voci, workers)
                        tot_weight += pb
                        if caso.ha_checkpoint(job_id, "extractor", ev.id, nome):
                            done_items += 1
                            done_weight += pb

            row["total_items"] = tot_items
            row["processed_items"] = min(done_items, tot_items)
            row["total_weight"] = tot_weight
            row["processed_weight"] = min(done_weight, tot_weight)
            _flush_job(caso, case_id, case_dir, row, ctrl)

            for ev, voci, nomi_estr in piani:
                if ctrl.should_stop():
                    _agg_terminazione()
                    return
                pw = _risolvi_password(ev, passwords)
                ad = adattatore_per(ev.adattatore)
                row["current_evidence"] = ev.id

                byte_estr = [n for n in nomi_estr if n in (_VOCE_EXTR + _BULK_BYTE_EXTR)]
                ev_estr = [n for n in nomi_estr if n in _EVIDENZA_EXTR]

                # -- 3a) Estrattori a byte (un contesto condiviso per evidenza) --
                byte_da_eseguire = [
                    n for n in byte_estr
                    if n != "cancellati"      # F2 opzione A: i cancellati girano in coda (fase DELETED)
                    and not caso.ha_checkpoint(job_id, "extractor", ev.id, n)
                ]
                if byte_da_eseguire and ad is not None:
                    ctx = None
                    chiudi = None
                    try:
                        ctx, chiudi = ad.contesto(ev, pw)
                    except Exception as exc:
                        for n in byte_da_eseguire:
                            err_r = errore_record(ev, None, n, exc, 0)
                            caso.aggiungi_record([err_r])
                            _bump_cov(n, err_r)
                        ctx = None

                    if ctx is not None:
                        try:
                            for nome in byte_da_eseguire:
                                if ctrl.should_stop():
                                    _agg_terminazione()
                                    return
                                row["current_extractor"] = nome
                                est = estrattore(nome)

                                if nome in ("testo", "media"):
                                    done_ids = caso.checkpoint_completati(job_id, "voce", ev.id, nome)
                                    pending = [v for v in voci if est.applicabile(v) and v.id not in done_ids]
                                    kw = {"workers": config.max_workers, "annullato": ctrl.should_stop,
                                          "max_bytes": config.max_file_bytes}
                                    if nome == "media":
                                        kw.update({
                                            "usa_ocr": config.extract_media_ocr,
                                            "usa_vlm": config.extract_media_vlm,
                                            "ocr": config.ocr_engine,
                                            "lang": config.ocr_lang,
                                        })
                                    rec_buf: list[Record] = []
                                    ckpt_buf: list[tuple] = []
                                    curr_vid: str | None = None
                                    curr_recs: list[Record] = []

                                    def _commit_curr_voce():
                                        nonlocal curr_vid, curr_recs
                                        if curr_vid is not None:
                                            rec_buf.extend(curr_recs)
                                            ckpt_buf.append((job_id, "voce", ev.id, nome, curr_vid))
                                            row["processed_items"] = int(row["processed_items"]) + 1
                                            row["processed_weight"] = float(row.get("processed_weight") or 0) + _peso_voce(nome, config.max_workers)
                                            curr_vid = None
                                            curr_recs = []

                                    try:
                                        for rec in est.estrai(pending, ctx, ev, **kw):
                                            if curr_vid is not None and rec.voce_id != curr_vid:
                                                _commit_curr_voce()
                                                if len(ckpt_buf) >= 25 or len(rec_buf) >= 250:
                                                    caso.aggiungi_record_con_checkpoint(rec_buf, ckpt_buf)
                                                    rec_buf.clear()
                                                    ckpt_buf.clear()
                                                    _flush_job(caso, case_id, case_dir, row, ctrl)
                                            if rec.voce_id:
                                                curr_vid = rec.voce_id
                                                curr_recs.append(rec)
                                                row["current_item"] = (rec.provenienza or {}).get("percorso") or rec.voce_id
                                            else:
                                                rec_buf.append(rec)
                                            _bump_cov(nome, rec)
                                        _commit_curr_voce()
                                    except ProcessCancelledError:
                                        # Non committiamo una voce interrotta a meta'; salviamo solo le voci gia' concluse
                                        curr_vid = None
                                        curr_recs = []
                                        raise
                                    finally:
                                        if rec_buf or ckpt_buf:
                                            caso.aggiungi_record_con_checkpoint(rec_buf, ckpt_buf)
                                            rec_buf.clear()
                                            ckpt_buf.clear()

                                    if not ctrl.should_stop():
                                        caso.marca_checkpoint(job_id, "extractor", ev.id, nome)
                                    _flush_job(caso, case_id, case_dir, row, ctrl)

                                elif nome == "db_app":
                                    row["current_item"] = ev.percorso
                                    _flush_job(caso, case_id, case_dir, row, ctrl)
                                    buf: list[Record] = []
                                    try:
                                        for rec in est.estrai(voci, ctx, ev,
                                                              annullato=ctrl.should_stop,
                                                              max_bytes=config.max_file_bytes):
                                            _bump_cov(nome, rec)
                                            buf.append(rec)
                                            if len(buf) >= 500:
                                                caso.aggiungi_record(buf)
                                                buf.clear()
                                            if ctrl.should_stop():
                                                break
                                    finally:
                                        if buf:
                                            caso.aggiungi_record(buf)
                                            buf.clear()
                                    if ctrl.should_stop():
                                        _agg_terminazione()
                                        return
                                    row["processed_items"] = int(row["processed_items"]) + 1
                                    row["processed_weight"] = float(row.get("processed_weight") or 0) + _peso_blocco("db_app", voci, config.max_workers)
                                    caso.marca_checkpoint(job_id, "extractor", ev.id, nome)
                                    _flush_job(caso, case_id, case_dir, row, ctrl)
                        finally:
                            if chiudi is not None:
                                chiudi()

                # -- 3b) Estrattori a livello di evidenza --
                for nome in ev_estr:
                    if ctrl.should_stop():
                        _agg_terminazione()
                        return
                    if caso.ha_checkpoint(job_id, "extractor", ev.id, nome):
                        continue
                    row["current_extractor"] = nome
                    row["current_item"] = ev.percorso
                    _flush_job(caso, case_id, case_dir, row, ctrl)

                    buf_ev: list[Record] = []
                    try:
                        gen = _esegui_estrattore_evidenza(nome, ev, ad, pw, case_dir, voci, config, ctrl)
                        for rec in gen:
                            _bump_cov(nome, rec)
                            buf_ev.append(rec)
                            if len(buf_ev) >= 500:
                                caso.aggiungi_record(buf_ev)
                                buf_ev.clear()
                            if ctrl.should_stop():
                                break
                    except ProcessCancelledError:
                        if buf_ev:
                            caso.aggiungi_record(buf_ev)
                            buf_ev.clear()
                        _agg_terminazione()
                        return
                    except Exception as exc:
                        _log.warning("estrattore %s fallito su %s: %s", nome, ev.percorso, exc)
                        err_rec = errore_record(ev, None, nome, exc, 0)
                        _bump_cov(nome, err_rec)
                        buf_ev.append(err_rec)
                    finally:
                        if buf_ev:
                            caso.aggiungi_record(buf_ev)
                            buf_ev.clear()

                    if ctrl.should_stop():
                        _agg_terminazione()
                        return
                    row["processed_items"] = int(row["processed_items"]) + 1
                    row["processed_weight"] = float(row.get("processed_weight") or 0) + _peso_blocco(nome, voci, config.max_workers)
                    caso.marca_checkpoint(job_id, "extractor", ev.id, nome)
                    _flush_job(caso, case_id, case_dir, row, ctrl)

            # -------- Fase 4: EXPORT opzionale --------
            if config.auto_export:
                if ctrl.should_stop():
                    _agg_terminazione()
                    return
                row["phase"] = PipelinePhase.EXPORT.value
                row["current_extractor"] = "export"
                row["current_item"] = job_id
                _flush_job(caso, case_id, case_dir, row, ctrl)
                if not caso.ha_checkpoint(job_id, "export", item_id=job_id):
                    out_dir = os.path.join(case_dir, "exports", job_id)
                    esporta_caso(caso, out_dir, struttura=True, contenuto=True)
                    row["export_id"] = job_id
                    caso.marca_checkpoint(job_id, "export", item_id=job_id)

            # -------- Fase 5: RECUPERO CANCELLATI (F2 opzione A) --------
            # I cancellati sono il canale lento e "scartabile": girano IN CODA, dopo che contenuti ed
            # export sono gia' pronti e consultabili. Stesso thread (niente concorrenza sul DB del caso);
            # flush + checkpoint restano per-DB, quindi la fase e' ripartibile come prima.
            if config.extract_deleted_sqlite and not ctrl.should_stop():
                est_c = estrattore("cancellati")
                row["phase"] = PipelinePhase.DELETED.value
                row["current_extractor"] = "cancellati"
                _flush_job(caso, case_id, case_dir, row, ctrl)
                for ev, voci, nomi_estr in piani:
                    if "cancellati" not in nomi_estr:
                        continue
                    if caso.ha_checkpoint(job_id, "extractor", ev.id, "cancellati"):
                        continue
                    if ctrl.should_stop():
                        _agg_terminazione()
                        return
                    pw = _risolvi_password(ev, passwords)
                    ad = adattatore_per(ev.adattatore)
                    if ad is None:
                        continue
                    done_ids = caso.checkpoint_completati(job_id, "voce", ev.id, "cancellati")
                    pending = [v for v in voci if est_c.applicabile(v) and v.id not in done_ids]
                    row["current_evidence"] = ev.id
                    ctx = None
                    chiudi = None
                    try:
                        ctx, chiudi = ad.contesto(ev, pw)
                    except Exception as exc:
                        for v in pending:
                            err_r = errore_record(ev, v, "cancellati", exc, 0)
                            caso.aggiungi_record([err_r])
                            _bump_cov("cancellati", err_r)
                        ctx = None
                    if ctx is not None:
                        try:
                            for v, recs_v in est_c.estrai_in_pool(
                                pending, ctx, ev, max_bytes=config.max_file_bytes,
                                workers=config.max_workers, annullato=ctrl.should_stop,
                            ):
                                if ctrl.should_stop():
                                    _agg_terminazione()
                                    return
                                row["current_item"] = v.percorso
                                for rec in recs_v:
                                    _bump_cov("cancellati", rec)
                                caso.aggiungi_record_con_checkpoint(
                                    recs_v, [(job_id, "voce", ev.id, "cancellati", v.id)]
                                )
                                row["processed_items"] = int(row["processed_items"]) + 1
                                row["processed_weight"] = float(row.get("processed_weight") or 0) + _peso_voce("cancellati", config.max_workers)
                                if row["processed_items"] % 10 == 0 or ctrl.should_stop():
                                    _flush_job(caso, case_id, case_dir, row, ctrl)
                        finally:
                            if chiudi is not None:
                                chiudi()
                    if not ctrl.should_stop():
                        caso.marca_checkpoint(job_id, "extractor", ev.id, "cancellati")
                    _flush_job(caso, case_id, case_dir, row, ctrl)

            if copertura:
                caso.copertura(copertura)
            _agg_terminazione()

        except ProcessCancelledError:
            _log.info("job=%s interrotto dallo stop del chiamante", job_id)
            _agg_terminazione()
        except Exception as exc:
            _log.error("job=%s errore fatale: %s\n%s", job_id, exc, traceback.format_exc())
            row["last_error"] = f"{type(exc).__name__}: {exc}"
            row["error_count"] = int(row.get("error_count") or 0) + 1
            row["elapsed_seconds"] = ctrl.finalize_elapsed()
            row["recent_warnings"] = ctrl.warning_handler.snapshot()
            row["coverage"] = copertura
            row["updated_at"] = utc_now_iso()
            if ctrl.stop_event.is_set() or ctrl.proc_registry.is_stopped:
                row["state"] = JobState.STOPPED.value
                row["finished_at"] = row["updated_at"]
            elif ctrl.pause_event.is_set():
                row["state"] = JobState.PAUSED.value
            else:
                row["state"] = JobState.FAILED.value
                row["finished_at"] = row["updated_at"]
            caso.salva_job(row)
            write_job_state_atomic(case_dir, status_from_row(case_id, row, ctrl))
        finally:
            caso.chiudi()


def _esegui_estrattore_evidenza(nome, ev, ad, pw, case_dir, voci, config: PipelineConfig, ctrl: JobController):
    if nome == "artefatti_win":
        yield from estrattore("artefatti_win").estrai(ev, ad, password=pw, annullato=ctrl.should_stop)
    elif nome == "plaso":
        yield from estrattore("plaso").estrai(
            ev, ad, password=pw, parsers=config.plaso_parsers, annullato=ctrl.should_stop
        )
    elif nome == "carving":
        yield from estrattore("carving").estrai(
            ev, ad, password=pw, caso_dir=case_dir, tetto=config.carving_limit,
            adattatore=ad, annullato=ctrl.should_stop, artifacts_subdir="artifacts",
        )
    elif nome == "telegram_desktop":
        yield from estrattore("telegram_desktop").estrai(
            ev, ad, password=pw, caso_dir=case_dir, voci=voci,
            annullato=ctrl.should_stop, max_bytes=config.max_file_bytes,
            artifacts_subdir="artifacts",
        )
    elif nome == "ufdr_report":
        yield from estrattore("ufdr_report").estrai(ev, ad, password=pw, annullato=ctrl.should_stop)
    elif nome == "email":
        _percorsi.aggiungi_src()
        import pst_reader
        _voci, messaggi = pst_reader.leggi_pst(ev.percorso, corpo_limite=0)
        for i, m in enumerate(messaggi):
            if ctrl.should_stop():
                break
            yield Record(
                id=f"{ev.id}#email#{i}",
                evidenza_id=ev.id,
                voce_id=None,
                tipo_record="email",
                estrattore="email",
                data=m.get("data"),
                provenienza={"cartella": m.get("cartella")},
                dati=m,
            )
