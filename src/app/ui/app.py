'''
App forense (NiceGUI), procedura guidata a 3 passi. La UI è una vista sottile: chiama solo la
façade del motore. Avvio: `PYTHONPATH=src poetry run python -m app.ui.app` (finestra desktop nativa;
se manca un backend webview, usare `avvia(native=False)` per aprirla nel browser).

Passi: ① Apri  ② Resoconto+Selezione+Estrazione  ③ Risultati (interruttore Albero/Tabella).
'''
import os
import asyncio

from nicegui import ui, run, app

from app.motore.facciata import Facciata
from app.motore import stima
from app.motore.esporta import esporta_caso
from app.ui import stato as S
from app.ui.file_picker import scegli_percorso

_f = Facciata()
_CASI_DEFAULT = os.path.join(os.path.expanduser("~"), "casi-forensi")
_MAX_RIGHE_TABELLA = 2000   # oltre, la tabella non regge (come l'albero): si restringe coi filtri


def _scrivi_file(percorso, b):
    with open(percorso, "wb") as f:
        f.write(b)


def _radici_ammesse():
    """Radici consentite per il file picker: da `APP_ALLOWED_ROOTS`, o in modalita' browser
    confina alla home utente e alla cartella predefinita dei casi."""
    env = os.environ.get("APP_ALLOWED_ROOTS")
    if env is not None:
        return [os.path.realpath(os.path.expanduser(p)) for p in env.split(os.pathsep) if p.strip()]
    finestra = getattr(getattr(app, "native", None), "main_window", None)
    if finestra is None:
        return [os.path.realpath(os.path.expanduser("~")), os.path.realpath(_CASI_DEFAULT)]
    return None


def costruisci():
    st = S.StatoApp()
    st.caso = None
    password = {}        # evidenza_id -> password inserita (isolata per sessione UI)

    def _chiudi_caso_corrente():
        c = getattr(st, "caso", None)
        if c is not None:
            try:
                c.chiudi()
            except Exception:
                pass
            st.caso = None

    try:
        def _alla_disconnessione():
            password.clear()
            _chiudi_caso_corrente()
        ui.context.client.on_disconnect(_alla_disconnessione)
    except Exception:
        pass

    ui.dark_mode(value=True)   # tema scuro fisso (non un interruttore)
    ui.label("Analisi forense").classes("text-2xl font-bold")
    with ui.stepper().props("vertical").classes("w-full") as stepper:

        # ---------------- ① Apri ----------------
        with ui.step("Apri"):
            ui.label("Indica una cartella, un archivio o un file singolo.")
            with ui.row().classes("w-full items-end"):
                percorso = ui.input("Percorso").classes("grow")

                async def sfoglia():
                    scelto = await scegli_percorso(iniziale=percorso.value or "~",
                                                   radici_ammesse=_radici_ammesse())
                    if scelto:
                        percorso.value = scelto

                ui.button("Sfoglia…", on_click=sfoglia).props("outline")
            ui.checkbox("Calcola gli hash dei file durante l'analisi (più lento)",
                        value=st.con_hash,
                        on_change=lambda e: setattr(st, "con_hash", e.value))
            ui.label("Spento: inventario veloce (struttura, date, tipo dall'estensione) senza leggere i file "
                     "— consigliato, minuti anche su dischi enormi. Acceso: legge OGNI file per calcolarne "
                     "MD5/SHA e il tipo dai byte (deduplica, catena di custodia) — su un disco grande può "
                     "richiedere ore.").classes("text-xs text-grey")
            elenco = ui.column().classes("w-full")

            async def analizza():
                perc = (percorso.value or "").strip()       # trim: uno spazio iniziale faceva fallire in silenzio
                percorso.value = perc
                if not perc:
                    ui.notify("Indica un percorso.", type="warning")
                    return
                analisi_task["t"] = asyncio.current_task()   # per l'annullo morbido dell'analisi
                analizza_btn.disable()                       # riscontro visibile durante i passi lenti
                annulla_an_btn.set_visibility(True)
                elenco.clear()
                with elenco:
                    ui.spinner(size="lg")
                    ui.label("Riconoscimento in corso…").classes("text-xs text-grey")
                try:
                    evid = await run.io_bound(_f.scopri, perc)   # fuori dal thread UI (veloce)
                    nuovo = S.stato_da_scopri(evid, perc)
                    st.percorso, st.evidenze, st.voci, st.selezione = nuovo.percorso, nuovo.evidenze, {}, {}
                    elenco.clear()                               # evidenze riconosciute + stato "inventario"
                    with elenco:
                        for e in S.gestite(st):
                            ui.label(f"✓ {e.formato} — {e.percorso}" + (" (cifrato)" if e.cifrato else "")) \
                                .classes("break-all")
                        for e in S.non_gestite(st):
                            ui.label(f"✗ {e.formato} — {e.percorso}  ({e.motivo})").classes("text-grey break-all")
                        if S.gestite(st):                        # l'inventario è il passo lento: tienilo VISIBILE qui
                            ui.spinner(size="lg")
                            ui.label("Inventario in corso… (gli archivi grandi richiedono un po')") \
                                .classes("text-xs text-grey")
                    if not S.gestite(st):
                        ui.notify("Nessuna evidenza riconosciuta in questo percorso.", type="warning")
                        return
                    caso_in.value = S.nome_caso_univoco(perc, _CASI_DEFAULT)   # nome nuovo per OGNI analisi
                    await aggiorna_resoconto()                   # qui gira l'inventario (29 s su un FFS completo)
                    stepper.next()
                except asyncio.CancelledError:               # annullo morbido: il lettore finisce in sottofondo
                    elenco.clear()
                    ui.notify("Analisi annullata.", type="warning")
                finally:
                    annulla_an_btn.set_visibility(False)
                    analizza_btn.enable()
                    analisi_task["t"] = None

            analisi_task = {"t": None}
            with ui.row().classes("items-center gap-2"):
                analizza_btn = ui.button("Analizza", on_click=analizza)
                annulla_an_btn = ui.button("✕ Annulla",
                                           on_click=lambda: analisi_task["t"] and analisi_task["t"].cancel()) \
                    .props("flat color=negative")
                annulla_an_btn.set_visibility(False)

            # oppure riapri un caso GIÀ salvato: niente analisi, i dati si leggono dal DB e si va ai Risultati
            ui.separator()
            ui.label("Oppure riapri un caso già salvato (niente analisi: i dati si leggono dal caso).") \
                .classes("text-xs text-grey")

            async def _apri_caso_esistente(cartella):
                cartella = (cartella or "").strip()
                if not S.e_cartella_caso(cartella):
                    ui.notify("Non è una cartella-caso valida (manca caso.sqlite).", type="negative")
                    return
                n = ui.notification("Apertura del caso…", spinner=True, timeout=None)
                try:
                    await asyncio.sleep(0.05)       # lascia dipingere lo spinner prima del lavoro sincrono
                    _chiudi_caso_corrente()
                    st.caso = _f.apri_caso(cartella)
                    _carica_risultati()             # ricostruisce evidenze/record dal DB
                    stepper.set_value("Risultati")  # salta direttamente al passo ④
                finally:
                    n.dismiss()

            with ui.row().classes("w-full items-end"):
                riapri_in = ui.input("Cartella del caso", value=_CASI_DEFAULT).classes("grow")

                async def sfoglia_caso():
                    # un caso è una CARTELLA .caso: scegli la cartella (nativo: dialog cartelle; browser: "Scegli questa cartella")
                    scelto = await scegli_percorso(iniziale=riapri_in.value or _CASI_DEFAULT,
                                                   solo_cartelle=True,
                                                   radici_ammesse=_radici_ammesse())
                    if scelto:
                        riapri_in.value = scelto

                ui.button("Sfoglia…", on_click=sfoglia_caso).props("outline")
                ui.button("📂 Apri caso", on_click=lambda: _apri_caso_esistente(riapri_in.value))

        # ---------------- ② Resoconto + Selezione + Estrazione (unico passo) ----------------
        with ui.step("Resoconto ed estrazione"):
            ui.label("Cosa c'è, cosa estrarre e dove salvarlo. Spunta gli estrattori per ogni evidenza.")
            with ui.row().classes("items-center gap-4 text-xs text-grey"):
                ui.label("Legenda albero:")
                ui.label("✓ utile")
                ui.label("? da approfondire")
                ui.label("✗ scartabile")
            ui.checkbox("Leggi le immagini con l'IA (VLM Qwen-VL, in locale)",
                        value=st.usa_vlm_media,
                        on_change=lambda e: setattr(st, "usa_vlm_media", e.value))
            ui.label("Vale per l'estrattore «media»: più lento e richiede Ollama attivo. "
                     "Se spento, i media hanno solo EXIF/pHash/OCR.").classes("text-xs text-grey")

            agg_stime = []           # callback di ricalcolo stima, uno per evidenza mostrata

            def _mostra_thread():
                from app.motore.estrattori import paralleli
                pes_lbl.text = f"~{paralleli.thread_da_pesantezza(st.pesantezza)} thread per media/testo"

            def _cambia_pesantezza(v):
                st.pesantezza = v
                _mostra_thread()
                for f in agg_stime:          # la nuova pesantezza cambia i tempi: ricalcola le stime
                    f()

            with ui.row().classes("items-center gap-2"):
                ui.label("Pesantezza del processo:").classes("text-sm")
                ui.toggle({"leggera": "Leggera", "bilanciata": "Bilanciata",
                           "intensa": "Intensa", "massima": "Massima"},
                          value=st.pesantezza,
                          on_change=lambda e: _cambia_pesantezza(e.value))
                pes_lbl = ui.label("").classes("text-xs text-grey")
            ui.label("Quanti thread usare per gli estrattori paralleli (media/testo): più alto = "
                     "più veloce ma più carico sulla macchina. Non influisce su db_app/cancellati.") \
                .classes("text-xs text-grey")
            _mostra_thread()

            with ui.row().classes("items-center gap-2"):
                ui.label("Motore OCR:").classes("text-sm")
                ui.select({v: e for v, e in S.motori_ocr_ui()}, value=st.ocr_engine,
                          on_change=lambda e: setattr(st, "ocr_engine", e.value))
            ui.label("Tesseract usa la CPU; EasyOCR la GPU se installata. "
                     "Compaiono solo i motori disponibili.").classes("text-xs text-grey")

            async def _applica_preset(fn):
                fn(st)                        # imposta st.selezione per tutte le evidenze gestite
                await aggiorna_resoconto()    # ridisegna le checkbox e ricalcola le stime
            with ui.row().classes("items-center gap-2"):
                ui.label("Preset:").classes("text-sm")
                ui.button("Completa",
                          on_click=lambda: _applica_preset(S.preset_completa)).props("outline dense")
                ui.button("Solo struttura",
                          on_click=lambda: _applica_preset(S.preset_solo_struttura)).props("outline dense")
            ui.label("«Completa» spunta tutti gli estrattori; «Solo struttura» li toglie tutti "
                     "(si salva solo l'albero dei file, veloce). In mezzo scegli liberamente.") \
                .classes("text-xs text-grey")
            riassunto_lbl = ui.label("").classes("text-sm text-primary")   # dice SEMPRE cosa verrà estratto

            def _agg_riassunto():
                riassunto_lbl.text = S.riassunto_estrazione(st)
            resoconto = ui.column().classes("w-full")

            # dove salvare il caso + avvio (prima era un passo separato: ora tutto qui)
            with ui.row().classes("w-full items-end"):
                caso_in = ui.input("Cartella del caso",
                                   value=os.path.join(_CASI_DEFAULT, "caso.caso")).classes("grow")

                async def sfoglia_caso():
                    scelto = await scegli_percorso(iniziale=os.path.dirname(caso_in.value) or "~",
                                                   solo_cartelle=True,
                                                   radici_ammesse=_radici_ammesse())
                    if scelto:
                        caso_in.value = S.nome_caso_univoco(st.percorso, scelto)   # nome univoco nella cartella scelta

                ui.button("Sfoglia…", on_click=sfoglia_caso).props("outline")
            ui.label("I risultati si salvano in una cartella «.caso» (con dentro caso.sqlite), "
                     "riapribile più tardi dal passo Risultati.").classes("text-xs text-grey break-all")
            barra = ui.linear_progress(value=0.0, show_value=False).props("instant-feedback")
            with ui.row().classes("items-center gap-2"):
                sp_estr = ui.spinner(size="sm")            # "in corso" come spinner, non testo grezzo
                sp_estr.set_visibility(False)
                stato_lbl = ui.label("")
            lav_corr = {"lav": None}               # estrazione in corso, per i pulsanti di stop
            annulla_modo = {"tieni": False}        # all'annullo: conservare i parziali o scartarli

            def _ferma(tieni):                     # stop cooperativo + scelta su che fare dei parziali
                annulla_modo["tieni"] = tieni
                if lav_corr["lav"]:
                    lav_corr["lav"].annulla()
            with ui.row():
                ui.button("Indietro", on_click=stepper.previous).props("flat")
                avvia_btn = ui.button("Avvia estrazione")
                tieni_btn = ui.button("⏹ Ferma e tieni",
                                      on_click=lambda: _ferma(True)).props("flat color=primary") \
                    .tooltip("Interrompe l'estrazione conservando i dati già estratti")
                annulla_btn = ui.button("✕ Annulla",
                                        on_click=lambda: _ferma(False)).props("flat color=negative") \
                    .tooltip("Interrompe e scarta i dati parziali")
                tieni_btn.set_visibility(False)
                annulla_btn.set_visibility(False)

            async def aggiorna_resoconto():
                resoconto.clear()
                agg_stime.clear()           # le vecchie callback puntano a label distrutte
                with resoconto:
                    for e in S.gestite(st):
                        with ui.card().classes("w-full"):
                            ui.label(f"{e.formato} — {e.percorso}").classes("font-bold break-all")
                            if e.cifrato and not password.get(e.id):
                                _blocco_sblocco(e)
                            else:
                                await _mostra_evidenza(e)
                _agg_riassunto()            # aggiorna "Verrà estratto: …" dopo il ridisegno

            def _blocco_sblocco(e):
                with ui.row().classes("items-center"):
                    pw = ui.input("Password", password=True)
                    sp = ui.spinner(size="sm")
                    sp.set_visibility(False)

                    async def sblocca():
                        sp.set_visibility(True)              # riscontro di caricamento durante l'inventario
                        try:
                            voci = await run.io_bound(_f.inventario, e, pw.value, st.con_hash)
                        except Exception as ex:
                            sp.set_visibility(False)
                            ui.notify(f"Sblocco fallito: {type(ex).__name__}", type="negative")
                            return
                        sp.set_visibility(False)
                        st.voci[e.id] = voci
                        password[e.id] = pw.value
                        await aggiorna_resoconto()

                    ui.button("Sblocca", on_click=sblocca)

            async def _mostra_evidenza(e):
                voci = st.voci.get(e.id)
                if voci is None:                             # inventario fuori dal thread UI, con spinner
                    sp = ui.spinner(size="lg")
                    attesa = ui.label("Inventario in corso…").classes("text-xs text-grey")
                    try:
                        voci = await run.io_bound(_f.inventario, e, password.get(e.id), st.con_hash)
                    finally:
                        sp.delete()
                        attesa.delete()
                    st.voci[e.id] = voci
                opz = _f.estraibili(e, voci)
                st.conteggi[e.id] = opz                      # conteggi per la stima dei tempi
                if e.id not in st.selezione:                 # estrattori TUTTI selezionati di default (poi si deseleziona)
                    st.selezione[e.id] = set(opz.keys())
                sel = st.selezione[e.id]

                def _agg_stima(eid=e.id):                    # aggiorna la riga di stima (selezione o pesantezza)
                    stima_lbl.text = S.descrivi_stima(st.conteggi.get(eid, {}),
                                                      st.selezione.get(eid, set()), st.pesantezza)
                agg_stime.append(_agg_stima)                 # il toggle pesantezza la richiama

                with ui.row().classes("items-center"):
                    for nome, n in opz.items():
                        etich = nome + (f" ({n})" if n else "")
                        ui.checkbox(etich, value=(nome in sel),
                                    on_change=lambda _e, eid=e.id, nm=nome:
                                    (S.toggle_selezione(st, eid, nm), _agg_stima(eid), _agg_riassunto()))
                stima_lbl = ui.label("").classes("text-xs text-amber-600")
                _agg_stima()
                albero, n_voci = S.albero_se_gestibile(voci)   # un FFS completo (~125k voci) va saltato
                if albero:
                    ui.tree(albero, label_key="label", node_key="id").classes("w-full max-h-60 overflow-auto")
                elif n_voci:
                    ui.label(f"📁 {n_voci} voci — anteprima dell'albero disattivata (troppo grande). "
                             "Naviga i contenuti dal passo Risultati (Tabella e Ricerca).") \
                        .classes("text-xs text-grey")

            def avvia_estrazione():
                gestite = S.gestite(st)
                if not gestite:
                    ui.notify("Nessuna evidenza da analizzare.", type="warning")
                    return
                sel = []
                for e in gestite:
                    nomi = sorted(st.selezione.get(e.id, set()))     # [] = «solo struttura»: salva le voci, niente contenuto
                    sel.append({"evidenza": e, "estrattori": nomi,
                                "voci": st.voci.get(e.id), "password": password.get(e.id),
                                "opzioni": S.opzioni_estrazione(st)})
                os.makedirs(os.path.dirname(caso_in.value) or ".", exist_ok=True)
                _chiudi_caso_corrente()
                try:
                    st.caso = _f.crea_caso(caso_in.value)
                except FileExistsError:
                    ui.notify("Esiste già un caso con questo nome: i dati si sommerebbero a quelli vecchi. "
                              "Cambia il nome della cartella del caso.", type="negative")
                    return
                st.caso_dir = caso_in.value
                avvia_btn.disable()
                annulla_modo["tieni"] = False       # intento di stop neutro finché non si preme
                annulla_btn.set_visibility(True)    # consenti di fermare l'estrazione (scarta)
                tieni_btn.set_visibility(True)      # ...o fermarla conservando i parziali
                sp_estr.set_visibility(True)        # spinner: estrazione in corso
                stato_lbl.text = "Estrazione avviata…"
                # costo stimato di ogni passo, nell'ORDINE della façade (byte prima, poi a livello di
                # evidenza): la barra e l'ETA sono pesati sul costo reale, non sul numero di passi
                from app.motore.estrattori import paralleli
                w_pes = paralleli.thread_da_pesantezza(st.pesantezza)   # pesi coerenti con la parallelizzazione
                passi_costo = []
                for it in sel:
                    cont = st.conteggi.get(it["evidenza"].id) or {}
                    byte_ = [n for n in it["estrattori"] if n in stima.SEC_PER_VOCE]
                    altri_ = [n for n in it["estrattori"] if n not in stima.SEC_PER_VOCE]
                    for n in byte_ + altri_:
                        passi_costo.append(stima.costo_passo(n, cont.get(n), workers=w_pes))
                tot_costo = sum(passi_costo) or 1.0
                lav = _f.estrai(sel, caso=st.caso)
                lav_corr["lav"] = lav

                def _fine_comune():
                    timer.active = False
                    sp_estr.set_visibility(False)
                    annulla_btn.set_visibility(False)
                    tieni_btn.set_visibility(False)
                    avvia_btn.enable()              # si può rilanciare (fix "una volta sola")
                    lav_corr["lav"] = None

                def tick():
                    # barra pesata sul costo (un passo 'media' pesa più di 'db_app'); niente ETA:
                    # con l'avanzamento a passi il tempo rimanente non è affidabile (la stima sta nel Resoconto)
                    fatti = min(round((S.avanzamento(lav) / 100) * len(passi_costo)), len(passi_costo))
                    # «solo struttura» non ha passi di costo: la barra segue direttamente il progresso del Lavoro
                    barra.value = (sum(passi_costo[:fatti]) / tot_costo) if passi_costo else (S.avanzamento(lav) / 100)
                    if lav.stato == "in_corso":
                        stato_lbl.text = lav.messaggio or "Estrazione in corso…"
                    elif lav.stato == "annullato":
                        _fine_comune()
                        tieni = annulla_modo["tieni"]
                        # i parziali sono già scritti in streaming: 'tieni' li conserva, altrimenti si scartano
                        st.caso = S.finalizza_annullo(st.caso, st.caso_dir, tieni)
                        if tieni:
                            barra.value = 1.0
                            stato_lbl.text = "Estrazione interrotta (dati parziali conservati)"
                            _carica_risultati()
                            ui.notify("Estrazione interrotta: i dati estratti finora sono stati conservati.",
                                      type="warning")
                            stepper.next()
                        else:
                            barra.value = 0.0
                            stato_lbl.text = "Estrazione annullata (dati scartati)"
                            ui.notify("Estrazione annullata: i dati parziali sono stati scartati.", type="warning")
                    elif lav.stato in ("finito", "errore"):
                        _fine_comune()
                        barra.value = 1.0      # a fine corsa la barra è piena (anche in «solo struttura»)
                        stato_lbl.text = "Completato" if lav.stato == "finito" else f"Errore: {lav.errore or 'estrazione fallita'}"
                        _chiudi_caso_corrente()
                        st.caso = _f.apri_caso(st.caso_dir)
                        _carica_risultati()
                        if lav.stato == "errore":
                            ui.notify(f"Estrazione terminata con errore: {lav.errore}", type="negative")
                        else:
                            ui.notify(f"Estrazione {lav.stato}: {lav.copertura}")
                        stepper.next()

                timer = ui.timer(0.3, tick)

            avvia_btn.on("click", lambda: avvia_estrazione())

        # ---------------- ④ Risultati ----------------
        with ui.step("Risultati"):
            info_caso = ui.label().classes("text-sm text-grey break-all")
            panoramica = ui.column().classes("w-full")        # pannello riassuntivo del caso
            vista = ui.toggle(["Tabella", "Albero"], value="Tabella")
            with ui.row().classes("items-center w-full"):
                cerca = ui.input("Cerca").classes("grow").props("clearable")
                sel_ev = ui.select({"": "(tutte le evidenze)"}, value="").classes("w-64")  # isola una sola evidenza
                ui.button("Cerca", on_click=lambda: _cerca()).props("icon=search")  # a destra della selezione evidenze
            chip_box = ui.row().classes("items-center gap-2 w-full flex-wrap")   # pillole-filtro per categoria
            subchip_box = ui.row().classes("items-center gap-2 w-full flex-wrap")  # 2° livello: sotto-tipi della categoria
            with ui.expansion("Filtri avanzati", icon="filter_alt").classes("w-full"):
                def _campo_data(etichetta):
                    # campo di sola lettura con calendario cliccabile; il valore è in italiano (GG/MM/AAAA)
                    inp = ui.input(etichetta).props("clearable dense readonly").classes("w-44")
                    with inp:
                        with ui.menu().props("no-parent-event") as menu:
                            cal = ui.date(mask="DD/MM/YYYY").bind_value(inp)
                            cal.on("update:model-value", lambda: _cerca())   # riquery alla scelta della data
                            ui.button("Chiudi", on_click=menu.close).props("flat").classes("w-full")
                        with inp.add_slot("append"):
                            ui.icon("event").classes("cursor-pointer").on("click", menu.open)
                    return inp
                with ui.row().classes("items-center gap-2 w-full flex-wrap"):
                    data_da = _campo_data("Da (GG/MM/AAAA)")
                    data_a = _campo_data("A (GG/MM/AAAA)")
                    sel_app = ui.select({"": "(tutte le app)"}, value="",
                                        label="App").props("dense").classes("w-48")
                    f_interloc = ui.input("Interlocutore / numero").props("clearable dense").classes("w-56")
                    sel_direzione = ui.select({"": "(ogni direzione)", "inviati": "↗ Inviati",
                                               "ricevuti": "↘ Ricevuti", "perse": "⚠ Perse"},
                                              value="", label="Direzione").props("dense").classes("w-40")
                    f_allegati = ui.checkbox("📎 Solo con allegati/media")   # email con allegati O chat con media
                    f_cancellati = ui.checkbox("🗑️ Solo cancellati")   # la lente: L1 file + L2 record cancellati
                    ui.button("Azzera filtri", on_click=lambda: _azzera_filtri()).props("flat")
            conteggio = ui.label("").classes("text-xs text-grey")
            tabella = ui.table(columns=[{"name": "tipo", "label": "tipo", "field": "tipo", "sortable": True},
                                        {"name": "estrattore", "label": "estrattore", "field": "estrattore",
                                         "sortable": True},
                                        {"name": "data", "label": "data", "field": "data", "sortable": True},
                                        {"name": "descrizione", "label": "descrizione", "field": "descrizione",
                                         "align": "left", "sortable": True}],
                               rows=[], row_key="id",
                               pagination=25).classes("w-full").props("wrap-cells")
            # resa italiana della data (GG/MM/AAAA) senza perdere l'ordinamento: il campo resta ISO,
            # è solo la cella a essere riformattata
            tabella.add_slot("body-cell-data", r'''
                <q-td key="data" :props="props">
                  {{ /^\d{4}-\d{2}-\d{2}/.test(props.value||'')
                     ? props.value.slice(8,10)+'/'+props.value.slice(5,7)+'/'+props.value.slice(0,4)+props.value.slice(10)
                     : (props.value||'') }}
                </q-td>
            ''')
            ui.label("Clic su una riga per i dettagli · clic sull'intestazione di una colonna per ordinare.") \
                .classes("text-xs text-grey")
            albero_box = ui.column().classes("w-full")
            async def _fai_esporta(cosa, out_dir, solo_utili, dlg):
                dlg.close()
                if not getattr(st, "caso", None):
                    ui.notify("Nessun caso aperto.", type="warning")
                    return
                struttura = cosa in ("entrambi", "struttura")
                contenuto = cosa in ("entrambi", "contenuto")
                try:
                    man = await run.io_bound(lambda: esporta_caso(
                        st.caso, out_dir, struttura=struttura, contenuto=contenuto, solo_utili=solo_utili))
                except Exception as ex:
                    ui.notify(f"Export fallito: {type(ex).__name__}: {ex}", type="negative")
                    return
                c = man["conteggi"]
                ui.notify(f"Export in {out_dir} — {c['documenti_struttura']} file, "
                          f"{c['documenti_contenuto']} contenuti", type="positive")

            async def _sfoglia_out(out_in):
                scelto = await scegli_percorso(iniziale=os.path.dirname(out_in.value) or "~",
                                               solo_cartelle=True,
                                               radici_ammesse=_radici_ammesse())
                if scelto:
                    out_in.value = scelto

            def _esporta_dialog():
                if not getattr(st, "caso", None):
                    ui.notify("Nessun caso aperto.", type="warning")
                    return
                n_voci = st.caso.conta("voci")
                n_rec = st.caso.conta("record")
                if not n_voci and not n_rec:
                    ui.notify("Il caso è vuoto: niente da esportare.", type="warning")
                    return
                opz, default = S.opzioni_export(n_voci, n_rec)      # offri solo ciò che c'è nel caso
                default_out = str(st.caso.cartella).rstrip("/") + "-export"     # cartella sorella del .caso
                with ui.dialog() as dlg, ui.card():
                    ui.label("Esporta il caso (formato JSONL + albero)").classes("font-bold")
                    ui.label(f"Esporta ciò che è già nel caso — NON ri-estrae. Nel caso: "
                             f"{n_voci} file (struttura), {n_rec} record (contenuto).").classes("text-xs text-grey")
                    cosa = ui.toggle(opz, value=default)
                    with ui.row().classes("w-full items-end"):
                        out_in = ui.input("Cartella di destinazione", value=default_out).classes("grow")
                        ui.button("Sfoglia…", on_click=lambda: _sfoglia_out(out_in)).props("outline dense")
                    solo_utili = ui.checkbox("Solo file utili (salta gli «scartabile»)")
                    with ui.row():
                        ui.button("Annulla", on_click=dlg.close).props("flat")
                        ui.button("Esporta",
                                  on_click=lambda: _fai_esporta(cosa.value, out_in.value, solo_utili.value, dlg))
                dlg.open()

            with ui.row().classes("w-full items-end"):
                ui.button("Indietro", on_click=stepper.previous).props("flat")
                ui.button("🔄 Nuova analisi", on_click=lambda: ui.navigate.reload()).props("outline")
                ui.button("Esporta…", on_click=lambda: _esporta_dialog()).props("outline")
                apri_in = ui.input("Apri caso (cartella)").classes("grow")
                ui.button("Apri caso", on_click=lambda: _apri_caso(apri_in.value))

            # categoria attiva ("" = tutti); cat_tipi = i tipo_record di quella categoria;
            # sottotipo = un singolo tipo_record scelto nei chip di 2° livello (None = tutta la categoria)
            filtro = {"chiave": "", "cat_tipi": None, "sottotipo": None}
            dati_vista = {"conteggi": {}}

            def _carica_risultati():
                if not getattr(st, "caso", None):
                    return
                info_caso.text = f"Caso salvato in: {st.caso.cartella}"
                n_voci = st.caso.conta("voci")     # COUNT istantaneo (non carica le voci)
                if not any(st.voci.values()):      # caso riaperto senza inventario in memoria:
                    st.evidenze = S.evidenze_da_caso(st.caso.leggi_evidenze())   # ricostruisci gli oggetti Evidenza
                    # Le voci in memoria servono solo all'albero (saltato oltre soglia) e a risolvere
                    # l'anteprima. Un disco reale ne ha MILIONI: caricarle tutte qui bloccava la UI
                    # ("connection lost"). Si caricano solo se poche; oltre soglia si risolvono per id.
                    if 0 < n_voci <= S.LIMITE_ALBERO:
                        st.voci = S.voci_per_evidenza(st.caso.leggi_voci())      # dal DB, così anteprima/apertura
                dati_vista["conteggi"] = st.caso.conta_tipi()                     # byte funzionano anche qui
                filtro["chiave"], filtro["cat_tipi"], filtro["sottotipo"] = "", None, None
                subchip_box.clear()
                sel_ev.options = {"": "(tutte le evidenze)",
                                  **{e["id"]: f"{e['formato']} — "
                                     f"{os.path.basename(e['percorso'].rstrip('/')) or e['percorso']}"
                                     for e in st.caso.leggi_evidenze()}}
                sel_ev.value = ""
                sel_ev.update()
                data_da.value = data_a.value = f_interloc.value = ""   # filtri avanzati puliti a ogni caso
                sel_app.value = sel_direzione.value = ""
                f_allegati.value = False
                f_cancellati.value = False
                _aggiorna_app()
                _mostra_panoramica()
                _costruisci_chip()
                _ricarica()
                albero_box.clear()
                with albero_box:
                    if any(st.voci.values()):             # voci in memoria (poche): albero per evidenza
                        for eid, vs in dict(st.voci).items():
                            alb, nv = S.albero_se_gestibile(vs)   # salta l'albero sugli FFS enormi
                            if alb:
                                ui.label(eid).classes("font-bold break-all")
                                ui.tree(alb, label_key="label", node_key="id").classes("w-full max-h-60 overflow-auto")
                            elif nv:
                                ui.label(f"{eid}: 📁 {nv} voci — albero troppo grande per l'anteprima "
                                         "(usa Tabella e Ricerca qui sopra).").classes("text-xs text-grey break-all")
                    elif n_voci:                          # caso enorme riaperto: voci non caricate in RAM
                        ui.label(f"📁 {n_voci} voci — albero non mostrato (troppe voci da renderizzare): "
                                 "naviga da Tabella e Ricerca qui sopra.").classes("text-xs text-grey break-all")
                # con 0 record (es. estrazione «solo struttura») parti dall'Albero: la Tabella sarebbe vuota
                v0 = S.vista_predefinita(st.caso.conta("record"))
                vista.value = v0
                vista.update()
                tabella.set_visibility(v0 == "Tabella")
                albero_box.set_visibility(v0 == "Albero")

            def _mostra_panoramica():
                panoramica.clear()
                eid = sel_ev.value or None                 # se un'evidenza è isolata, la panoramica la segue
                totale = sum(dati_vista["conteggi"].values())
                mn, mx = st.caso.intervallo_date(eid)
                evidenze = [e for e in st.caso.leggi_evidenze() if not eid or e["id"] == eid]
                with panoramica:
                    with ui.card().classes("w-full"):
                        ui.label("Anteprima del caso" + (" — evidenza selezionata" if eid else "")) \
                            .classes("font-bold")
                        for e in evidenze:
                            emoji, etich = S.descrivi_evidenza(e)       # riconoscimento amichevole dell'evidenza
                            ui.label(f"{emoji} {etich}").classes("text-sm font-medium break-all")
                            meta = e.get("meta") or {}
                            if meta:                                    # info dispositivo (iOS: da Info.plist)
                                ui.label("    " + " · ".join(f"{k}: {v}" for k, v in meta.items())) \
                                    .classes("text-xs text-grey break-all")
                            cats = S.categorie_da_conteggi(st.caso.conta_tipi(e["id"]))
                            if cats:                                    # "cosa contiene": prime categorie con conteggi
                                ui.label("    contiene: "
                                         + " · ".join(f"{c['etichetta']} ({c['n']})" for c in cats[:5])) \
                                    .classes("text-xs text-grey break-all")
                            nc = st.caso.conta_cancellati(e["id"])      # dati cancellati (L1 file + L2 record)
                            if nc:
                                ui.label(f"    🗑️ {nc} cancellati").classes("text-xs text-grey")
                            ui.label("    file: "
                                     + (os.path.basename(e["percorso"].rstrip("/")) or e["percorso"])) \
                                .classes("text-xs text-grey break-all")
                        riga = f"Totale: {totale} record estratti" + (" (in questa evidenza)" if eid else "")
                        if mn and mx:
                            riga += f" · dal {S.data_it(mn[:10])} al {S.data_it(mx[:10])}"
                        ui.label(riga).classes("text-sm text-grey")

            def _costruisci_chip():
                chip_box.clear()
                totale = sum(dati_vista["conteggi"].values())
                with chip_box:
                    _una_chip("", f"Tutti ({totale})", None)
                    for c in S.categorie_da_conteggi(dati_vista["conteggi"]):
                        _una_chip(c["chiave"], f"{c['etichetta']} ({c['n']})", c["tipi"])

            def _una_chip(chiave, etichetta, tipi):
                b = ui.button(etichetta, on_click=lambda: _seleziona_cat(chiave, tipi))
                if filtro["chiave"] != chiave:        # l'attiva è piena, le altre col solo contorno
                    b.props("outline")

            async def _seleziona_cat(chiave, tipi):
                filtro["chiave"], filtro["cat_tipi"], filtro["sottotipo"] = chiave, tipi, None
                _costruisci_chip()                    # aggiorna l'evidenziazione della pillola attiva
                _costruisci_subchip()                 # chip di 2° livello della categoria scelta
                await _cerca()

            def _costruisci_subchip():
                """Chip di secondo livello: i sotto-tipi della categoria attiva (es. in Account/Reti:
                Wi-Fi, Credenziali, Autofill...), per filtrare dentro la categoria. Nascosti se la
                categoria ha un solo sotto-tipo o è 'Tutti'."""
                subchip_box.clear()
                subs = S.sottocategorie(dati_vista["conteggi"], filtro["cat_tipi"]) if filtro["cat_tipi"] else []
                if not subs:
                    return
                with subchip_box:
                    ui.label("↳").classes("text-grey")
                    tot = sum(s["n"] for s in subs)
                    b0 = ui.button(f"Tutti ({tot})", on_click=lambda: _seleziona_sottotipo(None)).props("dense")
                    if filtro["sottotipo"] is not None:
                        b0.props("outline")
                    for s in subs:
                        b = ui.button(f"{s['etichetta']} ({s['n']})",
                                      on_click=lambda t=s["tipo"]: _seleziona_sottotipo(t)).props("dense")
                        if filtro["sottotipo"] != s["tipo"]:
                            b.props("outline")

            async def _seleziona_sottotipo(tipo):
                filtro["sottotipo"] = tipo            # None = tutta la categoria
                _costruisci_subchip()                 # aggiorna l'evidenziazione del sotto-chip attivo
                await _cerca()

            def _query_righe():
                filtri = {}
                tipi_eff = [filtro["sottotipo"]] if filtro["sottotipo"] else filtro["cat_tipi"]
                if tipi_eff:
                    filtri["tipi"] = tipi_eff
                if sel_ev.value:
                    filtri["evidenza_id"] = sel_ev.value
                if (dd := S.iso_da_it(data_da.value)):     # dal calendario (GG/MM/AAAA) all'ISO del filtro
                    filtri["data_da"] = dd
                if (da := S.iso_da_it(data_a.value)):
                    filtri["data_a"] = da
                if sel_app.value:
                    filtri["app"] = sel_app.value
                if (it := (f_interloc.value or "").strip()):
                    filtri["interlocutore"] = it
                if sel_direzione.value:
                    filtri["direzione"] = sel_direzione.value
                if f_allegati.value:
                    filtri["con_allegati_media"] = True
                if f_cancellati.value:
                    filtri["solo_cancellati"] = True
                # chiede una riga in più del tetto: così si capisce se ce ne sono altre da restringere
                righe = _f.query_caso(st.caso, filtri or None, cerca.value or None,
                                      limite=_MAX_RIGHE_TABELLA + 1)
                return S.righe_tabella(righe)

            def _aggiorna_app():
                """Popola il menu App con i valori presenti (nel caso o nell'evidenza isolata)."""
                apps = st.caso.app_distinte(sel_ev.value or None)
                sel_app.options = {"": "(tutte le app)", **{a: a for a in apps}}
                if sel_app.value not in sel_app.options:
                    sel_app.value = ""
                sel_app.update()

            async def _azzera_filtri():
                data_da.value = data_a.value = f_interloc.value = ""
                sel_app.value = sel_direzione.value = ""
                f_allegati.value = False
                f_cancellati.value = False
                for w in (data_da, data_a, f_interloc, sel_app, sel_direzione, f_allegati, f_cancellati):
                    w.update()
                await _cerca()

            def _mostra_righe(righe):
                extra = len(righe) > _MAX_RIGHE_TABELLA        # ne abbiamo chiesta una in più del tetto
                if extra:
                    righe = righe[:_MAX_RIGHE_TABELLA]
                tabella.rows = righe
                tabella.update()
                q = (cerca.value or "").strip()
                if extra:
                    conteggio.text = (f"primi {_MAX_RIGHE_TABELLA} risultati — ce ne sono altri: "
                                      "restringi con una categoria, i filtri avanzati o la ricerca")
                else:
                    conteggio.text = f"{len(righe)} risultati" + (f" per «{q}»" if q else "")

            def _ricarica():                       # sincrono: dopo estrazione o apertura caso
                if getattr(st, "caso", None):
                    _mostra_righe(_query_righe())

            async def _cerca():                    # interattivo: overlay di caricamento + query fuori dal thread UI
                if not getattr(st, "caso", None):
                    ui.notify("Nessun caso aperto.", type="warning")
                    return
                tabella.props("loading")           # spinner integrato della tabella (Quasar)
                try:
                    righe = await run.io_bound(_query_righe)
                finally:
                    tabella.props(remove="loading")
                _mostra_righe(righe)

            async def _apri_caso(cartella):
                cartella = (cartella or "").strip()
                if not S.e_cartella_caso(cartella):
                    ui.notify("Non è una cartella-caso valida (manca caso.sqlite).", type="negative")
                    return
                n = ui.notification("Apertura del caso…", spinner=True, timeout=None)
                try:
                    await asyncio.sleep(0.05)       # lascia dipingere lo spinner
                    _chiudi_caso_corrente()
                    st.caso = _f.apri_caso(cartella)
                    _carica_risultati()
                finally:
                    n.dismiss()

            async def _cambia_evidenza():
                # isolando un'evidenza, i conteggi delle pillole e la panoramica si ricalcolano su di essa;
                # si torna a "Tutti" così la tabella mostra tutti i record dell'evidenza scelta
                dati_vista["conteggi"] = st.caso.conta_tipi(sel_ev.value or None)
                filtro["chiave"], filtro["cat_tipi"], filtro["sottotipo"] = "", None, None
                _aggiorna_app()                       # le app disponibili dipendono dall'evidenza isolata
                _costruisci_chip()
                _costruisci_subchip()                 # svuota i sotto-chip (categoria azzerata)
                _mostra_panoramica()
                await _cerca()

            cerca.on("keydown.enter", lambda: _cerca())
            sel_ev.on("update:model-value", lambda: _cambia_evidenza())
            f_interloc.on("keydown.enter", lambda: _cerca())   # i campi data riqueryano dal calendario
            f_interloc.on("blur", lambda: _cerca())
            sel_app.on("update:model-value", lambda: _cerca())
            sel_direzione.on("update:model-value", lambda: _cerca())
            f_allegati.on("update:model-value", lambda: _cerca())
            f_cancellati.on("update:model-value", lambda: _cerca())
            vista.on("update:model-value",
                     lambda: (tabella.set_visibility(vista.value == "Tabella"),
                              albero_box.set_visibility(vista.value == "Albero")))
            # un solo dialog riusato (prima se ne creava uno nuovo a ogni clic -> si accumulavano e rallentavano)
            with ui.dialog() as dlg_dett, ui.card().classes("w-[42rem] max-w-full"):
                # user-select: text -> il testo del dettaglio è selezionabile/copiabile (anche in finestra nativa)
                dett_corpo = ui.column().classes("w-full").style("user-select: text; -webkit-user-select: text")
                anteprima_box = ui.column().classes("w-full")   # anteprima immagine: SOSTITUITA a ogni clic

            def _voce_evid(eid, vid):
                """(Evidenza, Voce) corrispondenti a una riga. L'evidenza da st.evidenze; la voce da
                st.voci se presente in memoria, altrimenti risolta per id dal DB (casi enormi: le voci
                non sono tutte in RAM). (None, voce|None) se l'evidenza non c'è."""
                ev = next((e for e in st.evidenze if e.id == eid), None)
                voce = next((v for v in st.voci.get(eid, []) if v.id == vid), None)
                if voce is None and vid and getattr(st, "caso", None):
                    voce = st.caso.leggi_voce(vid)       # non in memoria: una sola voce dal DB
                return ev, voce

            async def _byte_di(eid, vid):
                """Legge al volo i byte della voce dall'evidenza originale (niente copia nel caso).
                Restituisce (byte, Voce) o (None, None) dopo aver avvisato l'utente del motivo."""
                ev, voce = _voce_evid(eid, vid)
                if not ev or not voce:
                    ui.notify("File non più disponibile: riapri l'evidenza dal passo ① Apri.", type="warning")
                    return None, None
                if ev.cifrato and not password.get(eid):
                    ui.notify("Evidenza cifrata: reinserisci la password nel passo ① Apri.", type="warning")
                    return None, None
                try:
                    b = await run.io_bound(_f.leggi_bytes, ev, voce, password.get(eid))
                except Exception as ex:
                    ui.notify(f"Lettura fallita: {type(ex).__name__}", type="negative")
                    return None, None
                return b, voce

            async def _anteprima(eid, vid):
                b, voce = await _byte_di(eid, vid)
                if b is None:
                    return
                import base64
                mime = getattr(voce, "mime", None) or "image/jpeg"
                src = f"data:{mime};base64,{base64.b64encode(b).decode()}"
                anteprima_box.clear()                 # clic ripetuti: SOSTITUISCE, non impila
                with anteprima_box:
                    ui.image(src).classes("w-full").style("max-height: 60vh")

            async def _offri_salvataggio(b, nome):
                """Salva i byte dando all'utente dove metterli. In finestra NATIVA apre un dialogo
                'Salva con nome' (nel webview `ui.download` non attiva nessun download); nel browser
                usa il download classico."""
                finestra = app.native.main_window
                if finestra is not None:                 # modalità desktop nativa (pywebview)
                    import webview
                    tipo = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
                    scelto = await finestra.create_file_dialog(dialog_type=tipo, save_filename=nome)
                    if not scelto:                       # dialogo annullato
                        return
                    perc = scelto[0] if isinstance(scelto, (list, tuple)) else scelto
                    try:
                        await run.io_bound(_scrivi_file, perc, b)
                    except Exception as ex:
                        ui.notify(f"Salvataggio fallito: {type(ex).__name__}", type="negative")
                        return
                    ui.notify(f"Salvato: {perc}", type="positive")
                else:                                    # modalità browser
                    ui.download.content(b, nome)

            async def _salva(eid, vid):
                b, voce = await _byte_di(eid, vid)
                if b is None:
                    return
                nome = os.path.basename((voce.percorso or "file").rstrip("/")) or "file"
                await _offri_salvataggio(b, nome)

            async def _byte_carvato(riga):
                """Byte di un file_carvato (L3): stanno nella cartella del caso, non nell'immagine."""
                rel = (riga.get("_dati") or {}).get("file")
                if not st.caso or not rel:
                    ui.notify("File carvato non disponibile: riapri il caso.", type="warning")
                    return None
                try:
                    return await run.io_bound(_f.leggi_carvato, st.caso.cartella, rel)
                except Exception as ex:
                    ui.notify(f"Lettura fallita: {type(ex).__name__}", type="negative")
                    return None

            async def _anteprima_carvato(riga):
                b = await _byte_carvato(riga)
                if b is None:
                    return
                import base64
                src = f"data:image/jpeg;base64,{base64.b64encode(b).decode()}"
                anteprima_box.clear()
                with anteprima_box:
                    ui.image(src).classes("w-full").style("max-height: 60vh")

            async def _salva_carvato(riga):
                b = await _byte_carvato(riga)
                if b is None:
                    return
                rel = (riga.get("_dati") or {}).get("file") or "file"
                await _offri_salvataggio(b, os.path.basename(rel))

            async def _salva_allegato(eid, msg_id, idx, nome):
                """Allegato di un'email (PST): letto al volo dal file, senza passare per una Voce."""
                ev = next((e for e in st.evidenze if e.id == eid), None)
                if not ev or msg_id is None:
                    ui.notify("Allegato non più disponibile: riapri il caso.", type="warning")
                    return
                try:
                    b = await run.io_bound(_f.leggi_allegato_pst, ev, msg_id, idx)
                except Exception as ex:
                    ui.notify(f"Lettura allegato fallita: {type(ex).__name__}", type="negative")
                    return
                await _offri_salvataggio(b, nome)

            def _mostra_dettaglio(e):
                riga = next((a for a in (e.args or []) if isinstance(a, dict) and "_dati" in a), None)
                if not riga:
                    return
                titolo, campi = S.dettaglio(riga.get("tipo"), riga.get("_dati"), riga.get("_prov"),
                                            riga.get("estrattore"), cancellato=riga.get("_cancellato", False))
                dett_corpo.clear()
                anteprima_box.clear()                 # niente anteprima vecchia su una riga nuova
                with dett_corpo:
                    ui.label(titolo).classes("text-lg font-bold break-all")
                    for etichetta, valore in campi:
                        with ui.row().classes("w-full items-start"):
                            ui.label(f"{etichetta}:").classes("font-bold w-36 shrink-0")
                            ui.label(str(valore)).classes("grow break-all whitespace-pre-wrap")
                    allegati = S.allegati_di(riga.get("_dati")) if riga.get("tipo") == "email" else []
                    if allegati:
                        ui.label("Allegati:").classes("font-bold")
                        eid_e = riga.get("_eid")
                        msg_id = (riga.get("_dati") or {}).get("id")
                        for a in allegati:
                            with ui.row().classes("w-full items-center"):
                                meta = " · ".join(x for x in (a.get("tipo"),
                                                              S.dimensione_umana(a["dimensione"])) if x)
                                ui.label(f"📎 {a['nome']}" + (f" ({meta})" if meta else "")) \
                                    .classes("grow break-all")
                                ui.button("💾 Salva",
                                          on_click=lambda e=eid_e, mid=msg_id, idx=a["idx"], nome=a["nome"]:
                                          _salva_allegato(e, mid, idx, nome)).props("outline dense")
                    eid, vid = riga.get("_eid"), riga.get("_vid")
                    _ev, voce = _voce_evid(eid, vid)
                    if riga.get("tipo") == "messaggio" and (riga.get("_dati") or {}).get("media") \
                            and not S.apribile(voce):        # media WhatsApp/chat non esportato
                        ui.label("⚠️ File multimediale non presente nell'estrazione.") \
                            .classes("text-xs text-grey")
                    with ui.row():
                        if riga.get("tipo") in ("file_carvato", "telegram_media"):   # byte nel caso, non nell'immagine
                            _dcarv = riga.get("_dati") or {}
                            if _dcarv.get("tipo") in ("immagine", "png", "jpg", "gif"):
                                ui.button("🖼️ Anteprima",
                                          on_click=lambda r=riga: _anteprima_carvato(r)).props("outline")
                            ui.button("💾 Salva file",
                                      on_click=lambda r=riga: _salva_carvato(r)).props("outline")
                        elif S.apribile(voce):               # la voce ha byte rileggibili
                            if S.e_immagine(voce):
                                ui.button("🖼️ Anteprima",
                                          on_click=lambda e=eid, v=vid: _anteprima(e, v)).props("outline")
                            ui.button("💾 Salva file",
                                      on_click=lambda e=eid, v=vid: _salva(e, v)).props("outline")
                        ui.button("Chiudi", on_click=dlg_dett.close).props("flat")
                dlg_dett.open()

            tabella.on("rowClick", _mostra_dettaglio)


def _backend_nativo_disponibile():
    """True solo se pywebview può DAVVERO caricare un backend: GTK (gi + WebKit2) o Qt
    (qtpy + QtWebEngine). Deve combaciare con ciò che importa pywebview: altrimenti il nativo
    parte e poi va in crash (pywebview usa `qtpy`, non il binding Qt diretto)."""
    for versione in ("4.1", "4.0"):
        try:
            import gi
            gi.require_version("WebKit2", versione)
            from gi.repository import WebKit2  # noqa: F401
            return True
        except Exception:
            pass
    try:
        import qtpy  # noqa: F401
        from qtpy import QtWebEngineWidgets  # noqa: F401
        return True
    except Exception:
        pass
    return False


def avvia(native=None, host=None):
    """native=None: finestra desktop se c'è un backend webview, altrimenti nel browser.
    Forzabile con APP_NATIVE=1/0. `host` di default è `127.0.0.1` (override via `APP_HOST`)."""
    if native is None:
        env = os.environ.get("APP_NATIVE")
        native = (env == "1") if env in ("0", "1") else _backend_nativo_disponibile()
    host_eff = host or os.environ.get("APP_HOST", "127.0.0.1")
    if not native:
        print(f"Nessun backend webview nativo: apro nel browser → http://{host_eff}:8080")
    ui.page("/")(costruisci)
    # finestra nativa più larga all'avvio; window_size forzerebbe native=True, quindi solo se nativo
    if native:
        ui.run(native=True, host=host_eff, window_size=(1280, 900), title="Analisi forense", reload=False)
    else:
        ui.run(native=False, host=host_eff, title="Analisi forense", reload=False)


if __name__ in {"__main__", "__mp_main__"}:
    avvia()
