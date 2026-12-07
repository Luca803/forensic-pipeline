'''
Dettagli "umani" del dispositivo per la Panoramica del caso, estratti in modo puro (niente I/O):
- Android: dai file `build.prop` (coppie chiave=valore). Su Android moderno (Treble) modello e
  produttore stanno nelle varianti per-partizione (`ro.product.vendor.model`, …); la partizione
  `system` spesso riporta valori generici ("mainline"/"generic"), che qui vengono scartati.
- Windows: dal report di `artefatti/registro.analizza` (ProductName/build/computer/…).
La façade fa l'I/O (legge i byte / apre il registro) e passa qui i dati grezzi.
'''

_GENERICI = {"", "mainline", "generic", "unknown"}

# ordine di preferenza delle partizioni per modello/produttore (le prime sono le più affidabili)
_PARTIZIONI = ("", "vendor", "product", "odm", "system_ext", "vendor_dlkm", "odm_dlkm",
               "system", "system_dlkm")


def props_da_testo(testo):
    """Coppie chiave=valore da un build.prop (salta commenti e righe vuote; primo valore vince)."""
    props = {}
    for riga in (testo or "").splitlines():
        riga = riga.strip()
        if riga and not riga.startswith("#") and "=" in riga:
            chiave, _, valore = riga.partition("=")
            props.setdefault(chiave.strip(), valore.strip())
    return props


def _campo_prodotto(props, campo):
    """Primo valore non generico tra `ro.product.model` e le varianti `ro.product.<part>.model`."""
    for part in _PARTIZIONI:
        chiave = f"ro.product.{campo}" if not part else f"ro.product.{part}.{campo}"
        v = (props.get(chiave) or "").strip()
        if v and v.lower() not in _GENERICI:
            return v
    return None


def android_da_props(props):
    """Dizionario {etichetta: valore} con i dettagli del dispositivo Android; {} se nulla di utile."""
    props = props or {}
    produttore = _campo_prodotto(props, "manufacturer")
    modello = _campo_prodotto(props, "model")
    dispositivo = " ".join(x for x in (produttore, modello) if x)
    rel = (props.get("ro.build.version.release") or "").strip()
    sdk = (props.get("ro.build.version.sdk") or "").strip()
    if rel:
        android = rel + (f" (API {sdk})" if sdk else "")
    else:
        android = f"API {sdk}" if sdk else ""
    out = {}
    if dispositivo:
        out["Dispositivo"] = dispositivo
    if android:
        out["Android"] = android
    patch = (props.get("ro.build.version.security_patch") or "").strip()
    if patch:
        out["Patch sicurezza"] = patch
    build = (props.get("ro.build.display.id") or "").strip()
    if build:
        out["Build"] = build
    return out


def ios_da_plist(sysver, prefs):
    """Dizionario {etichetta: valore} dell'identità iOS, dai plist di un'estrazione FFS (che non ha
    `Info.plist` come i backup): `sysver` = SystemVersion.plist, `prefs` = SystemConfiguration/
    preferences.plist. Etichette coerenti coi backup iOS: Dispositivo (ComputerName), Modello
    (codice hardware, es. N104AP), iOS (versione + build). {} se nulla di utile."""
    sysver = sysver or {}
    prefs = prefs or {}
    out = {}
    nome = ((prefs.get("System") or {}).get("System") or {}).get("ComputerName")
    if nome:
        out["Dispositivo"] = str(nome)
    modello = prefs.get("Model")
    if modello:
        out["Modello"] = str(modello)
    ver = (sysver.get("ProductVersion") or "").strip()
    if ver:
        build = (sysver.get("ProductBuildVersion") or "").strip()
        out["iOS"] = ver + (f" ({build})" if build else "")
    return out


def windows_da_registro(report):
    """Dizionario {etichetta: valore} dal report di `registro.analizza`; {} se vuoto."""
    r = report or {}
    sis = r.get("sistema") or {}
    out = {}
    if r.get("computer"):
        out["Computer"] = r["computer"]
    prodotto = sis.get("prodotto")
    if prodotto:
        build = sis.get("build")
        out["Sistema"] = f"{prodotto}" + (f" (build {build})" if build else "")
    if sis.get("proprietario"):
        out["Proprietario"] = sis["proprietario"]
    if sis.get("installato"):
        out["Installato"] = sis["installato"]
    fuso = (r.get("fuso_orario") or {}).get("nome")
    if fuso and not str(fuso).startswith("@"):     # "@tzres.dll,-112" è un segnaposto, non leggibile
        out["Fuso orario"] = fuso
    return out
