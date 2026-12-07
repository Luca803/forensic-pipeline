'''
Estrattore "telegram_desktop" (a livello di evidenza): individua tutte le cartelle `tdata` di
Telegram Desktop (file `key_datas`) nel filesystem dell'evidenza, le decifra via `telegram_desktop`
ed emette Record (account, impostazioni, media). I media decifrati si salvano in
`<caso>/telegram_desktop/<hash16>/...`, cosi' restano apribili/esportabili a caso riaperto.

Tutto OFFLINE (AES-IGE/CTR via PyCryptodome): niente accesso online, niente testo delle chat (non e`
in locale).
'''
import os

from .base import Estrattore, registra
from ..modello import Record
from .. import _percorsi

_percorsi.aggiungi_src()
import telegram_desktop  # noqa: E402
from forense_io import ev_dir_hash, log_forense  # noqa: E402
from sorgente_byte import leggi_byte  # noqa: E402

_log = log_forense("estrattori.telegram_desktop")


class TelegramDesktopEstrattore(Estrattore):
    nome = "telegram_desktop"

    def applicabile(self, voce):
        return False            # a livello di evidenza, non per singola voce

    def _salva_media(self, caso_dir, ev_id, n, m, artifacts_subdir=""):
        """Scrive i byte del media decifrato in `<caso>/[<artifacts_subdir>/]telegram_desktop/<hash16>/mNNNNN.ext`
        e ritorna il percorso RELATIVO (con '/'). Rilancia `OSError` su errore di scrittura."""
        ext = m.get("tipo") or "bin"
        cartella = ev_dir_hash(ev_id)
        prefisso = f"{artifacts_subdir.strip('/')}/" if artifacts_subdir else ""
        rel = f"{prefisso}telegram_desktop/{cartella}/m{n:05}.{ext}"
        if caso_dir:
            dest = os.path.join(caso_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(m.get("byte") or b"")
        return rel

    def estrai(self, evidenza, adattatore=None, password=None, caso_dir=None, voci=None,
               annullato=None, max_bytes=None, artifacts_subdir=""):
        if voci is None:
            if adattatore is None:
                return
            voci = adattatore.inventario(evidenza, password)
        kd_list = [v for v in voci if os.path.basename(str(v.percorso or "")) == "key_datas"]
        if not kd_list:
            return

        # Deduplica eventuali percorsi identici mantenendo l'ordine di scoperta
        radici_viste = set()
        profili = []
        for kd_v in kd_list:
            radice = os.path.dirname(str(kd_v.percorso or "")).replace("\\", "/")
            if radice in radici_viste:
                continue
            radici_viste.add(radice)
            voci_tdata = {}
            for v in voci:
                p = str(v.percorso or "").replace("\\", "/")
                if radice:
                    if p == radice + "/key_datas" or p.startswith(radice + "/"):
                        voci_tdata[p[len(radice) + 1:]] = v
                else:
                    voci_tdata[p] = v
            profili.append((radice, voci_tdata))

        ctx, chiudi = adattatore.contesto(evidenza, password)
        n_media = 0
        i = 0
        try:
            iter_fn = getattr(telegram_desktop, "itera_tdata", telegram_desktop.apri_tdata)
            for radice, voci_tdata in profili:
                if annullato is not None and annullato():
                    break

                def leggi_file(nome, _vt=voci_tdata):
                    v = _vt.get(nome)
                    if v is None:
                        return None
                    try:
                        return leggi_byte({"percorso": v.percorso, "sorgente": v.sorgente}, ctx, max_bytes=max_bytes)
                    except Exception as e:
                        _log.warning("lettura file tdata %r fallita: %s", nome, e)
                        return None

                for rec in iter_fn(leggi_file, list(voci_tdata), passcode=password or ""):
                    if annullato is not None and annullato():
                        break
                    art = rec.get("artefatto")
                    if art == "telegram_media":
                        try:
                            rel = self._salva_media(caso_dir, evidenza.id, n_media, rec,
                                                    artifacts_subdir=artifacts_subdir)
                        except OSError as e:
                            _log.warning("scrittura media Telegram fallita (%s): %s", rec.get("nome"), e)
                            yield Record(id=f"{evidenza.id}#telegram_desktop#err{i}", evidenza_id=evidenza.id,
                                         voce_id=None, tipo_record="errore", estrattore="telegram_desktop",
                                         provenienza={"profilo": radice or None, "file": rec.get("nome")},
                                         dati={"errore": f"OSError: {e}"})
                            i += 1
                            continue
                        n_media += 1
                        yield Record(id=f"{evidenza.id}#telegram_desktop#{i}", evidenza_id=evidenza.id,
                                     voce_id=None, tipo_record="telegram_media",
                                     estrattore="telegram_desktop",
                                     provenienza={"percorso": rel, **({"profilo": radice} if radice else {})},
                                     dati={"tipo": rec.get("tipo"), "nome": rec.get("nome"), "file": rel})
                    elif art == "errore":
                        yield Record(id=f"{evidenza.id}#telegram_desktop#err{i}", evidenza_id=evidenza.id,
                                     voce_id=None, tipo_record="errore", estrattore="telegram_desktop",
                                     provenienza={"profilo": radice} if radice else {},
                                     dati={"errore": rec.get("errore")})
                    else:
                        yield Record(id=f"{evidenza.id}#telegram_desktop#{i}", evidenza_id=evidenza.id,
                                     voce_id=None, tipo_record=art or "telegram",
                                     estrattore="telegram_desktop",
                                     provenienza={"file": rec.get("file"), **({"profilo": radice} if radice else {})},
                                     dati=rec)
                    i += 1
        finally:
            chiudi()


registra(TelegramDesktopEstrattore())
