'''
La façade del motore: unico ingresso per la UI (e per la CLI). Riconosce le evidenze, ne
costruisce l'inventario, dice cosa è estraibile, ed esegue l'estrazione scelta in background,
scrivendo i Record nel caso man mano (streaming) e tenendo un riepilogo di copertura.
'''
import contextlib
import inspect
import os

from . import riconoscimento
from .adattatori import adattatore_per
from .estrattori import estrattore
from .estrattori.base import errore_record
from .modello import Record
from .lavoro import Lavoro
from .caso import Caso
from . import _percorsi

_percorsi.aggiungi_src()
from forense_io import MAX_FILE_BYTES, attacca_log_caso, log_forense, read_bounded  # noqa: E402

_log = log_forense("facciata")

# estrattori "a byte" (consumano voci + ctx); gli altri sono a livello di evidenza
_BYTE = ("testo", "media", "db_app", "cancellati")


def _accetta(fn, nome):
    """True se `fn` dichiara il parametro `nome` (così si passa `annullato` solo a chi lo accetta:
    media/testo sì, db_app/cancellati no)."""
    try:
        return nome in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


class Facciata:
    # --- scoperta e resoconto ---
    def scopri(self, percorso):
        return riconoscimento.scopri(percorso)

    def inventario(self, evidenza, password=None, con_hash=True):
        """`con_hash`: se True (default, come la CLI) calcola gli hash dei file (legge ogni file:
        lento sui dischi grandi); se False fa solo la camminata dei metadati + tipo (veloce).
        Oggi incide solo sull'adattatore `ewf`; gli altri lo accettano e lo ignorano."""
        ad = adattatore_per(evidenza.adattatore)
        return ad.inventario(evidenza, password, con_hash=con_hash) if ad else []

    def estraibili(self, evidenza, voci):
        """{nome_estrattore: n_voci_applicabili | None}. None = estrattore a livello di evidenza."""
        out = {}
        for nome in _BYTE:
            est = estrattore(nome)
            n = sum(1 for v in voci if est.applicabile(v))
            if n:
                out[nome] = n
        if evidenza.adattatore in ("ewf", "dfvfs"):
            out["artefatti_win"] = None
            _percorsi.aggiungi_src()
            import plaso_runner                       # super-timeline: solo se Plaso è raggiungibile
            if plaso_runner.disponibilita() is not None:
                out["plaso"] = None
            import carving_runner                      # carving L3: solo se blkls + foremost ci sono
            if carving_runner.disponibilita() is not None:
                out["carving"] = None
        if evidenza.adattatore == "pst":
            out["email"] = None
        if evidenza.adattatore == "ufdr":
            out["ufdr_report"] = None
        # Telegram Desktop: offerto se tra le voci c'e` un file `key_datas` (radice di un `tdata`)
        if any(os.path.basename(str(v.percorso or "")) == "key_datas" for v in voci):
            out["telegram_desktop"] = None
        return out

    # --- caso (persistenza) ---
    def crea_caso(self, cartella, nome=None):
        import os
        return Caso.crea(cartella, nome or os.path.basename(str(cartella).rstrip("/")))

    def apri_caso(self, cartella):
        return Caso.apri(cartella)

    def query_caso(self, caso, filtri=None, testo=None, limite=None):
        return caso.query(filtri, testo, limite=limite)

    def leggi_carvato(self, caso_dir, rel):
        """Byte di un file prodotto da un estrattore e salvato NEL CASO (carving L3 in `carvati/`,
        media Telegram Desktop in `telegram_desktop/`), non nell'immagine. `rel` è il percorso
        relativo salvato nel record (`dati['file']`). CONFINATO alle cartelle di output del caso
        (niente path traversal)."""
        p = os.path.realpath(os.path.join(caso_dir, rel))
        basi = [os.path.realpath(os.path.join(caso_dir, d)) for d in ("carvati", "telegram_desktop", "artifacts")]
        if not any(os.path.commonpath([b, p]) == b for b in basi):
            raise ValueError(f"percorso fuori dalle cartelle di output del caso: {rel}")
        with open(p, "rb") as f:
            return read_bounded(f, MAX_FILE_BYTES)

    def leggi_bytes(self, evidenza, voce, password=None):
        """Byte grezzi di una voce (per l'anteprima media nella UI): apre il contesto, legge, chiude."""
        _percorsi.aggiungi_src()
        from sorgente_byte import leggi_byte
        ad = adattatore_per(evidenza.adattatore)
        ctx, chiudi = ad.contesto(evidenza, password)
        try:
            return leggi_byte({"sorgente": voce.sorgente}, ctx)
        finally:
            chiudi()

    def leggi_allegato_pst(self, evidenza, msg_id, idx, password=None):
        """Byte di un allegato di un messaggio PST (per salvarlo dalla UI). Il PST gestito non è
        cifrato: legge direttamente dal file. `password` accettata per simmetria con leggi_bytes."""
        _percorsi.aggiungi_src()
        import pst_reader
        return pst_reader.leggi_allegato(evidenza.percorso, msg_id, idx)

    # --- estrazione ---
    def estrai(self, selezione, password_per_evidenza=None, avanza=None, caso=None):
        """`selezione` = lista di dict {evidenza, estrattori:[nomi], voci?:[Voce], password?, opzioni?}.
        `opzioni` = {nome_estrattore: {kwargs}} passati a quel solo estrattore (es. {"media": {"usa_vlm": True}}).
        Esegue in background; scrive i Record nel `caso` man mano; ritorna il `Lavoro`."""
        pw_globali = password_per_evidenza or {}

        def lavoro_fn(lav):
            with (attacca_log_caso(caso.cartella) if caso else contextlib.nullcontext()):
                _esegui_lavoro(lav)

        def _esegui_lavoro(lav):
            # ogni item vale almeno 1 passo: così anche "solo struttura" (estrattori vuoti, solo le voci)
            # porta la barra al 100% invece di restare a 0
            totale = sum(len(it["estrattori"]) or 1 for it in selezione) or 1
            fatti = 0
            copertura = {}
            for it in selezione:
                if lav.annullato:                   # annullo cooperativo: i parziali li scarta la UI
                    break
                ev = it["evidenza"]
                password = it.get("password") or pw_globali.get(ev.id)
                ad = adattatore_per(ev.adattatore)
                voci = it.get("voci")
                if voci is None and ad is not None:
                    try:
                        voci = ad.inventario(ev, password)
                    except Exception as e:      # inventario fallito (pw errata, immagine rotta): isola l'evidenza
                        if caso:
                            caso.aggiungi_record([errore_record(ev, None, "inventario", e, 0)])
                        fatti += len(it["estrattori"]) or 1   # coerente con `totale` (min 1 passo per item)
                        lav.progresso = fatti / totale
                        if avanza:
                            avanza(lav)
                        continue
                voci = voci or []
                opzioni = it.get("opzioni") or {}   # {nome_estrattore: {kwargs}}; solo l'estrattore nominato li riceve
                if caso:                        # salva evidenza + voci nel caso, così si può riaprire e navigare
                    if not getattr(ev, "meta", None):
                        ev.meta = self._meta_dispositivo(ev, ad, voci, password)
                    caso.aggiungi_evidenza(ev)
                    if voci:
                        caso.aggiungi_voci(voci)

                if not it["estrattori"]:        # "solo struttura": nessun contenuto, le voci sono il passo
                    fatti += 1
                    lav.progresso = fatti / totale
                    if avanza:
                        avanza(lav)
                    continue

                byte_estr = [n for n in it["estrattori"] if n in _BYTE]
                altri = [n for n in it["estrattori"] if n not in _BYTE]

                # estrattori a byte: un solo contesto per evidenza
                if byte_estr:
                    try:
                        ctx, chiudi = ad.contesto(ev, password)
                    except Exception as e:
                        for nome in byte_estr:
                            self._conta(copertura, nome, [errore_record(ev, None, nome, e, 0)], caso, ev, lav)
                            fatti += 1
                            lav.progresso = fatti / totale
                            if avanza:
                                avanza(lav)
                        ctx = None
                    if ctx is not None:
                        try:
                            for nome in byte_estr:
                                if lav.annullato:
                                    break
                                lav.messaggio = f"{ev.formato}: {nome}"
                                est = estrattore(nome)
                                kw = dict(opzioni.get(nome, {}))
                                if _accetta(est.estrai, "annullato"):   # annullo DENTRO il pool parallelo
                                    kw["annullato"] = lambda: lav.annullato
                                self._conta(copertura, nome,
                                            est.estrai(voci, ctx, ev, **kw),
                                            caso, ev, lav)
                                fatti += 1
                                lav.progresso = fatti / totale
                                if avanza:
                                    avanza(lav)
                        finally:
                            chiudi()

                # estrattori a livello di evidenza
                for nome in altri:
                    if lav.annullato:
                        break
                    lav.messaggio = f"{ev.formato}: {nome}"
                    self._conta(copertura, nome,
                                self._livello_evidenza(nome, ev, ad, password,
                                                       caso_dir=caso.cartella if caso else None,
                                                       voci=voci),
                                caso, ev, lav)
                    fatti += 1
                    lav.progresso = fatti / totale
                    if avanza:
                        avanza(lav)

            lav.copertura = copertura
            if caso:
                caso.copertura(copertura)

        return Lavoro(lavoro_fn).avvia()

    # --- interni ---
    def _conta(self, copertura, nome, record_iter, caso, evidenza, lav=None):
        """Scorre i Record (streaming), li scrive nel caso A BLOCCHI (meno commit) e aggiorna la copertura.
        Un imprevisto nel generatore diventa un record 'errore' (con evidenza e id univoco) e si prosegue.
        Se `lav` è annullato, smette di consumare (un passo lungo come `media` si ferma entro ~1 elemento)."""
        c = copertura.setdefault(nome, {"ok": 0, "errori": 0, "saltati": 0})
        buf = []
        try:
            for rec in record_iter:
                if rec.tipo_record == "errore":
                    c["errori"] += 1
                elif rec.tipo_record == "saltato":   # fallimento benigno: NON e' un errore reale
                    c["saltati"] += 1
                else:
                    c["ok"] += 1
                buf.append(rec)
                if len(buf) >= 500:
                    if caso:
                        caso.aggiungi_record(buf)
                    buf = []
                if lav is not None and lav.annullato:   # annullo: salva il buffer e smetti
                    break
            if buf and caso:
                caso.aggiungi_record(buf)
        except Exception as e:                     # imprevisto nell'estrattore: salva il buffer, poi 1 record errore
            if buf and caso:
                caso.aggiungi_record(buf)
            c["errori"] += 1
            if caso:
                n = c["ok"] + c["errori"]
                caso.aggiungi_record([Record(id=f"{evidenza.id}#{nome}#fallback{n}", evidenza_id=evidenza.id,
                                             tipo_record="errore", estrattore=nome,
                                             dati={"errore": f"{type(e).__name__}: {e}"})])

    def _meta_dispositivo(self, ev, ad=None, voci=None, password=None):
        """Metadati del dispositivo per la panoramica. iOS: Info.plist. Android (FFS/.ab): build.prop.
        Windows (ewf/dfvfs): registro (ProductName/computer/…). {} se non ricavabili."""
        if ev.adattatore in ("ios", "ios_cifrato"):
            import os
            import plistlib
            p = os.path.join(ev.percorso, "Info.plist")
            if not os.path.isfile(p):
                return {}
            try:
                with open(p, "rb") as f:
                    d = plistlib.load(f)
            except Exception:
                return {}
            campi = [("Dispositivo", "Device Name"), ("Modello", "Product Type"),
                     ("iOS", "Product Version"), ("Numero", "Phone Number"),
                     ("Seriale", "Serial Number"), ("Ultimo backup", "Last Backup Date")]
            out = {}
            for etichetta, chiave in campi:
                v = d.get(chiave)
                if v not in (None, ""):
                    out[etichetta] = str(v)
            return out
        if ev.adattatore in ("ewf", "dfvfs"):                 # immagine disco: identità dal registro di Windows.
            return self._meta_windows(ev, ad, password)       # un build.prop qualunque sul disco (emulatore/SDK
            # Android, Docker, WSL...) NON è il dispositivo: niente _meta_android per i dischi
        meta = self._meta_android(ev, ad, voci, password)     # mobile Android (FFS/.ab/UFDR): build.prop
        if meta:
            return meta
        meta = self._meta_ios_fs(ev, ad, voci, password)      # mobile iOS (FFS): plist di sistema (no build.prop)
        if meta:
            return meta
        return {}

    def _meta_android(self, ev, ad, voci, password):
        """Dettagli dal/dai build.prop tra le voci (FFS Android, backup .ab). {} se assenti."""
        import os
        if not ad or not voci:
            return {}
        bp = [v for v in voci
              if os.path.basename((v.percorso or "").replace("\\", "/").rstrip("/")) == "build.prop"
              and getattr(v, "sorgente", None)]
        if not bp:
            return {}
        _percorsi.aggiungi_src()
        from sorgente_byte import leggi_byte
        from .dispositivo import props_da_testo, android_da_props
        props = {}
        try:
            ctx, chiudi = ad.contesto(ev, password)
        except Exception as e:
            _log.warning("apertura contesto metadati Android fallita su %s: %s", ev.percorso, e)
            return {}
        try:
            for v in bp:
                try:
                    b = leggi_byte({"sorgente": v.sorgente}, ctx)
                    for k, val in props_da_testo(b.decode("utf-8", "replace")).items():
                        props.setdefault(k, val)
                except Exception as e:
                    _log.debug("lettura build.prop fallita (%s): %s", v.percorso, e)
        finally:
            chiudi()
        return android_da_props(props)

    def _meta_ios_fs(self, ev, ad, voci, password):
        """Identità iOS da un'estrazione FFS (che non ha l'`Info.plist` dei backup): legge
        `System/Library/CoreServices/SystemVersion.plist` (versione) e
        `SystemConfiguration/preferences.plist` (Model + ComputerName). {} se assenti."""
        if not ad or not voci:
            return {}

        def _trova(suffisso):
            for v in voci:
                p = (v.percorso or "").replace("\\", "/")
                if p.endswith(suffisso) and getattr(v, "sorgente", None):
                    return v
            return None

        v_sys = _trova("System/Library/CoreServices/SystemVersion.plist")
        v_pref = _trova("SystemConfiguration/preferences.plist")
        if not v_sys and not v_pref:
            return {}
        _percorsi.aggiungi_src()
        import plistlib
        from sorgente_byte import leggi_byte
        from .dispositivo import ios_da_plist
        try:
            ctx, chiudi = ad.contesto(ev, password)
        except Exception as e:
            _log.warning("apertura contesto metadati iOS FFS fallita su %s: %s", ev.percorso, e)
            return {}

        def _carica(v):
            if not v:
                return {}
            try:
                return plistlib.loads(leggi_byte({"sorgente": v.sorgente}, ctx)) or {}
            except Exception as e:
                _log.debug("lettura plist iOS fallita (%s): %s", v.percorso, e)
                return {}

        try:
            sysver = _carica(v_sys)
            prefs = _carica(v_pref)
        finally:
            chiudi()
        return ios_da_plist(sysver, prefs)

    def _meta_windows(self, ev, ad, password):
        """Dettagli dal registro di Windows, riusando `artefatti/registro.analizza` su `fs_tsk`."""
        if not ad or not hasattr(ad, "fs_tsk"):
            return {}
        _percorsi.aggiungi_src()
        from .dispositivo import windows_da_registro
        try:
            res = ad.fs_tsk(ev, password)
        except Exception as e:
            _log.warning("apertura fs_tsk per metadati Windows fallita su %s: %s", ev.percorso, e)
            return {}
        if not res:
            return {}
        img, partizioni = res
        try:
            import analizza as orch                 # artefatti/analizza.py (ha ANALIZZATORI["registro"])
            registro = orch.ANALIZZATORI.get("registro")
            if not registro:
                return {}
            for part in partizioni:
                try:
                    meta = windows_da_registro(registro(part["fs"]))
                except Exception as e:
                    _log.debug("lettura registro su partizione offset=%s fallita: %s", part.get("offset"), e)
                    continue
                if meta:
                    return meta
            return {}
        finally:
            try:
                img.close()
            except Exception as e:
                _log.debug("errore chiusura immagine _meta_windows: %s", e)

    def _livello_evidenza(self, nome, ev, ad, password=None, caso_dir=None, voci=None):
        """Generatore di Record per gli estrattori a livello di evidenza (artefatti_win, plaso,
        carving, email). `caso_dir` serve al carving per salvare i byte dei file recuperati."""
        if nome == "artefatti_win":
            yield from estrattore("artefatti_win").estrai(ev, ad, password=password)
        elif nome == "plaso":
            yield from estrattore("plaso").estrai(ev, ad, password=password)
        elif nome == "carving":
            yield from estrattore("carving").estrai(ev, ad, password=password, caso_dir=caso_dir,
                                                    adattatore=ad)
        elif nome == "telegram_desktop":
            yield from estrattore("telegram_desktop").estrai(ev, ad, password=password,
                                                             caso_dir=caso_dir, voci=voci)
        elif nome == "ufdr_report":
            yield from estrattore("ufdr_report").estrai(ev, ad, password=password)
        elif nome == "email":
            _percorsi.aggiungi_src()
            import pst_reader
            _voci, messaggi = pst_reader.leggi_pst(ev.percorso, corpo_limite=0)
            for i, m in enumerate(messaggi):
                yield Record(id=f"{ev.id}#email#{i}", evidenza_id=ev.id, voce_id=None,
                             tipo_record="email", estrattore="email", data=m.get("data"),
                             provenienza={"cartella": m.get("cartella")}, dati=m)
