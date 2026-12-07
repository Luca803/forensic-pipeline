'''
Selettore di file/cartelle lato-server: siccome l'app gira in locale, naviga il filesystem
della macchina e funziona anche nel browser (non serve un backend nativo). `voci_cartella` è
logica pura (testabile, con confinamento opzionale alle radici ammesse); `scegli` è il dialog
NiceGUI che la usa.
'''
import os

from nicegui import ui


def _radici_da_env():
    env = os.environ.get("APP_ALLOWED_ROOTS", "")
    return [os.path.realpath(os.path.expanduser(p)) for p in env.split(os.pathsep) if p.strip()]


def _normalizza_radici(radici_ammesse):
    if radici_ammesse is None:
        return _radici_da_env()
    return [os.path.realpath(os.path.expanduser(str(p))) for p in radici_ammesse if p]


def _dentro_radici(percorso_real, radici):
    if not radici:
        return True
    for r in radici:
        try:
            if os.path.commonpath([r, percorso_real]) == r:
                return True
        except ValueError:
            continue
    return False


def voci_cartella(percorso, radici_ammesse=None):
    """(base_assoluta, righe) dove righe = [{nome, percorso, cartella}] con la risalita al padre
    in testa, poi le cartelle, poi i file (ordinati). Se `percorso` è un file, usa la sua cartella.
    Quando `radici_ammesse` (o env `APP_ALLOWED_ROOTS`) è valorizzata, blocca traversal e
    symlink che escono dalle radici consentite."""
    radici = _normalizza_radici(radici_ammesse)
    default_base = radici[0] if radici else "~"
    base = os.path.abspath(os.path.expanduser(percorso or default_base))
    if not os.path.isdir(base):
        base = os.path.dirname(base) or (radici[0] if radici else "/")
    if radici:
        base_real = os.path.realpath(base)
        if not _dentro_radici(base_real, radici) or not os.path.isdir(base_real):
            base = next((r for r in radici if os.path.isdir(r)), radici[0])
        else:
            base = base_real

    righe = []
    padre = os.path.dirname(base)
    if padre and padre != base and (not radici or _dentro_radici(os.path.realpath(padre), radici)):
        righe.append({"nome": "⬆  ..", "percorso": padre, "cartella": True})
    try:
        voci = list(os.scandir(base))
    except OSError:
        voci = []

    dirs, files = [], []
    for e in voci:
        try:
            if radici and not _dentro_radici(os.path.realpath(e.path), radici):
                continue
            if e.is_dir():
                dirs.append(e)
            elif e.is_file():
                files.append(e)
        except OSError:
            continue

    for e in sorted(dirs, key=lambda x: x.name.lower()):
        righe.append({"nome": e.name, "percorso": e.path, "cartella": True})
    for e in sorted(files, key=lambda x: x.name.lower()):
        righe.append({"nome": e.name, "percorso": e.path, "cartella": False})
    return base, righe


async def scegli_percorso(iniziale="~", solo_cartelle=False, radici_ammesse=None):
    """Dialog di scelta del percorso. In finestra NATIVA usa il dialog di sistema (pywebview);
    nel browser ripiega sul selettore lato-server `scegli` confinato alle `radici_ammesse`."""
    from nicegui import app
    radici = _normalizza_radici(radici_ammesse)
    if not isinstance(iniziale, str):              # robustezza: mai propagare valori strani
        iniziale = radici[0] if radici else "~"
    finestra = getattr(getattr(app, "native", None), "main_window", None)
    if finestra is not None:                       # modalità nativa: dialog dell'OS (WindowProxy, async)
        import webview
        direc = os.path.abspath(os.path.expanduser(iniziale or (radici[0] if radici else "~")))
        if not os.path.isdir(direc):
            direc = os.path.dirname(direc) or (radici[0] if radici else os.path.expanduser("~"))
        if radici and not _dentro_radici(os.path.realpath(direc), radici):
            direc = radici[0]
        FD = getattr(webview, "FileDialog", None)  # pywebview recenti: enum FileDialog; vecchi: costanti
        if FD is not None:
            tipo = FD.FOLDER if solo_cartelle else FD.OPEN
        else:
            tipo = webview.FOLDER_DIALOG if solo_cartelle else webview.OPEN_DIALOG
        res = await finestra.create_file_dialog(tipo, directory=direc, allow_multiple=False)  # async: await diretto
        if res:
            scelto = res[0] if isinstance(res, (list, tuple)) else res
            if radici and not _dentro_radici(os.path.realpath(scelto), radici):
                return None
            return scelto
        return None
    return await scegli(iniziale, solo_cartelle=solo_cartelle, radici_ammesse=radici_ammesse)


async def scegli(percorso_iniziale="~", solo_cartelle=False, radici_ammesse=None):
    """Dialog: naviga le cartelle; clic su un file lo seleziona; 'Scegli questa cartella' prende
    la cartella corrente. Ritorna il percorso scelto (assoluto) oppure None se annullato."""
    radici = _normalizza_radici(radici_ammesse)
    stato = {"base": None}
    with ui.dialog() as dialog, ui.card().classes("w-[40rem]"):
        titolo = ui.label().classes("font-mono text-sm")
        lista = ui.column().classes("w-full max-h-96 overflow-auto gap-0")
        with ui.row().classes("justify-end w-full"):
            ui.button("Annulla", on_click=lambda: dialog.submit(None)).props("flat")

            def _scegli_corrente():
                b = stato["base"]
                if not b or (radici and not _dentro_radici(os.path.realpath(b), radici)):
                    dialog.submit(None)
                else:
                    dialog.submit(b)

            ui.button("Scegli questa cartella", on_click=_scegli_corrente)

        def mostra(percorso):
            base, righe = voci_cartella(percorso, radici_ammesse=radici_ammesse)
            stato["base"] = base
            titolo.text = base
            lista.clear()
            with lista:
                for r in righe:
                    icona = "📁" if r["cartella"] else "📄"

                    def on_click(_e=None, r=r):
                        if r["cartella"]:
                            mostra(r["percorso"])
                        elif not solo_cartelle:
                            if not radici or _dentro_radici(os.path.realpath(r["percorso"]), radici):
                                dialog.submit(r["percorso"])

                    ui.button(f"{icona}  {r['nome']}", on_click=on_click) \
                        .props("flat no-caps align=left").classes("w-full")

        mostra(percorso_iniziale)
    return await dialog
