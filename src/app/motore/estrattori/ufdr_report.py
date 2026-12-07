"""Estrattore streaming dei dati decodificati in `report.xml` di un UFDR Cellebrite.

Emitte Record normalizzati (messaggi, email, chiamate, contatti, posizioni) con i corpi completi
anche quando l'estrazione testuale dai documenti generici è disattivata.
"""
from __future__ import annotations

import zipfile

from .base import Estrattore, errore_record, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()
from forense_io import log_forense  # noqa: E402

_log = log_forense("estrattori.ufdr_report")


def _party_str(val):
    if isinstance(val, str):
        return val.strip() or None
    if isinstance(val, list):
        parti = [_party_str(x) for x in val]
        parti = [p for p in parti if p]
        return ", ".join(parti) if parti else None
    if isinstance(val, dict):
        for k in ("Identifier", "Name", "Address", "EmailAddress", "PhoneNumber", "Value"):
            v = val.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        vals = [str(v).strip() for v in val.values() if isinstance(v, str) and v.strip()]
        return vals[0] if vals else None
    return None


def _float_opt(val):
    try:
        return float(val) if val not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _int_opt(val):
    try:
        return int(float(val)) if val not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _normalizza_modello(mtype, campi):
    """Mappa `(model_type, campi)` Cellebrite in `(tipo_record, data, dati_dict)` o `None`."""
    mt = (mtype or "").lower()
    data = campi.get("TimeStamp") or campi.get("Date") or campi.get("CreationTime")

    if mt in ("instantmessage", "sms", "mms", "chatmessage", "message"):
        testo = campi.get("Body") or campi.get("Text") or campi.get("Snippet") or ""
        de_dir = str(campi.get("Direction") or campi.get("Folder") or "").lower()
        da_me = de_dir in ("outgoing", "sent", "inviato", "true")
        mitt = _party_str(campi.get("From"))
        dest = _party_str(campi.get("To")) or _party_str(campi.get("Participants"))
        interloc = (dest if da_me else mitt) or mitt or dest
        return (
            "messaggio",
            data,
            {
                "app": campi.get("Source") or campi.get("Platform") or mtype,
                "interlocutore": interloc,
                "testo": testo,
                "da_me": da_me,
                "data": data,
                "mittente": mitt,
                "destinatario": dest,
                "derivato": True,
            },
        )

    if mt == "email":
        mitt = _party_str(campi.get("From"))
        dest = _party_str(campi.get("To"))
        cc = _party_str(campi.get("Cc"))
        return (
            "email",
            data,
            {
                "artefatto": "email",
                "da": mitt,
                "mittente": mitt,
                "a": dest,
                "cc": cc,
                "oggetto": campi.get("Subject"),
                "corpo": campi.get("Body") or campi.get("Snippet") or "",
                "data": data,
                "derivato": True,
            },
        )

    if mt == "call":
        d_raw = str(campi.get("Direction") or campi.get("Type") or "").lower()
        direz_map = {
            "incoming": "entrante",
            "outgoing": "uscente",
            "missed": "persa",
        }
        direz = direz_map.get(d_raw, d_raw or "sconosciuta")
        parte = _party_str(campi.get("Parties")) or _party_str(campi.get("From")) or _party_str(campi.get("To"))
        dur_s = _int_opt(campi.get("Duration") or campi.get("DurationSeconds"))
        return (
            "chiamata",
            data,
            {
                "artefatto": "chiamata",
                "numero": parte,
                "contatto": parte,
                "direzione": direz,
                "durata_s": dur_s or 0,
                "data": data,
                "derivato": True,
            },
        )

    if mt == "contact":
        recapiti = []
        entries = campi.get("Entries")
        if isinstance(entries, list):
            for ent in entries:
                p = _party_str(ent)
                if p:
                    recapiti.append(p)
        elif isinstance(entries, dict):
            p = _party_str(entries)
            if p:
                recapiti.append(p)
        for k in ("PhoneNumber", "EmailAddress", "UserID"):
            if isinstance(campi.get(k), str) and campi[k]:
                recapiti.append(campi[k])
        return (
            "contatto",
            data,
            {
                "artefatto": "contatto",
                "nome": campi.get("Name") or campi.get("DisplayName") or "",
                "organizzazione": campi.get("Organization"),
                "recapiti": recapiti,
                "derivato": True,
            },
        )

    if mt in ("location", "position"):
        lat = _float_opt(campi.get("Latitude") or (campi.get("Position") or {}).get("Latitude") if isinstance(campi.get("Position"), dict) else campi.get("Latitude"))
        lon = _float_opt(campi.get("Longitude") or (campi.get("Position") or {}).get("Longitude") if isinstance(campi.get("Position"), dict) else campi.get("Longitude"))
        if lat is None and lon is None:
            return None
        return (
            "posizione",
            data,
            {
                "artefatto": "posizione",
                "gps": {"lat": lat, "lon": lon},
                "data": data,
                "descrizione": campi.get("Description") or campi.get("Name"),
                "derivato": True,
            },
        )

    return None


class UfdrReportEstrattore(Estrattore):
    nome = "ufdr_report"

    def applicabile(self, voce):
        return False  # estrattore a livello di evidenza UFDR

    def estrai(self, evidenza, adattatore=None, password=None, annullato=None):
        import ufdr

        try:
            with zipfile.ZipFile(evidenza.percorso) as zf:
                if "report.xml" not in zf.namelist():
                    return
                with zf.open("report.xml") as rf:
                    for idx, (mtype, campi) in enumerate(ufdr.itera_modelli(rf)):
                        if annullato is not None and annullato():
                            break
                        norm = _normalizza_modello(mtype, campi)
                        if norm is None:
                            continue
                        tipo_rec, data, dati = norm
                        yield Record(
                            id=f"{evidenza.id}#ufdr_report#{idx}",
                            evidenza_id=evidenza.id,
                            voce_id=None,
                            tipo_record=tipo_rec,
                            estrattore="ufdr_report",
                            data=data,
                            provenienza={"archivio": "report.xml", "model_type": mtype},
                            dati=dati,
                        )
        except Exception as e:
            _log.warning("lettura report.xml UFDR fallita su %s: %s", evidenza.percorso, e)
            yield errore_record(evidenza, None, "ufdr_report", e, 0)


registra(UfdrReportEstrattore())
