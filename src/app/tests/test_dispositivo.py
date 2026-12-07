'''
Dettagli dispositivo per la Panoramica: parsing puro di `build.prop` (Android) e mappatura del
report di `registro.analizza` (Windows). L'integrazione legge il dispositivo dal campione FFS reale.
'''
import os
import pytest

from app.motore.dispositivo import props_da_testo, android_da_props, windows_da_registro, ios_da_plist


def test_props_da_testo_salta_commenti_e_vuote():
    testo = "# commento\n\nro.a=1\nro.b = due \n# altro\nro.a=IGNORATO\n"
    p = props_da_testo(testo)
    assert p["ro.a"] == "1" and p["ro.b"] == "due"       # trim + primo valore vince


def test_android_da_props_preferisce_modello_non_generico():
    props = {
        "ro.product.system.model": "mainline",          # generico: da scartare
        "ro.product.system.manufacturer": "Google",
        "ro.product.vendor.model": "Pixel 7a",
        "ro.product.vendor.manufacturer": "Google",
        "ro.build.version.release": "14", "ro.build.version.sdk": "34",
        "ro.build.version.security_patch": "2024-01-05", "ro.build.display.id": "UQ1A.240105.004",
    }
    meta = android_da_props(props)
    assert meta["Dispositivo"] == "Google Pixel 7a"
    assert meta["Android"] == "14 (API 34)"
    assert meta["Patch sicurezza"] == "2024-01-05" and meta["Build"] == "UQ1A.240105.004"


def test_android_da_props_vuoto_se_niente_di_utile():
    assert android_da_props({"ro.product.system.model": "mainline"}) == {}


def test_windows_da_registro_mappa_i_campi():
    report = {"computer": "PC-FORENSE",
              "sistema": {"prodotto": "Windows 10 Pro", "build": "19041",
                          "proprietario": "Analyst", "installato": "2020-01-02T03:04:05Z"},
              "fuso_orario": {"nome": "W. Europe Standard Time"}}
    meta = windows_da_registro(report)
    assert meta["Computer"] == "PC-FORENSE"
    assert meta["Sistema"] == "Windows 10 Pro (build 19041)"
    assert meta["Proprietario"] == "Analyst" and meta["Installato"].startswith("2020-01-02")
    assert meta["Fuso orario"] == "W. Europe Standard Time"


def test_windows_da_registro_vuoto():
    assert windows_da_registro({}) == {} and windows_da_registro(None) == {}


def test_windows_da_registro_scarta_fuso_segnaposto():
    """Il fuso orario come risorsa DLL ('@tzres.dll,-112') non è leggibile: va omesso."""
    meta = windows_da_registro({"computer": "PC", "fuso_orario": {"nome": "@tzres.dll,-112"}})
    assert meta == {"Computer": "PC"}


TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
FFS_ANDROID = os.path.join(TD, "05_mobile", "hickman_android14", "EXTRACTION_FFS.zip")
FFS_IOS = os.path.join(TD, "05_mobile", "hickman_ios16", "EXTRACTION_FFS.zip")


def test_meta_dispositivo_android_dal_campione():
    """Integrazione: dal FFS Android reale la Panoramica ricava modello e versione dai build.prop.
    Le voci build.prop si enumerano dal central directory dello zip (niente inventario completo)."""
    if not os.path.exists(FFS_ANDROID):
        pytest.skip("campione FFS Android assente")
    import zipfile
    from app.motore.facciata import Facciata
    from app.motore.adattatori import adattatore_per
    from app.motore.modello import Voce
    f = Facciata()
    ev = [e for e in f.scopri(FFS_ANDROID) if e.gestito][0]
    membri = [n for n in zipfile.ZipFile(FFS_ANDROID).namelist() if n.rsplit("/", 1)[-1] == "build.prop"]
    voci = [Voce(id=f"bp:{m}", evidenza_id=ev.id, percorso=m, tipo="file",
                 sorgente={"tipo": "zip", "membro": m}) for m in membri]
    meta = f._meta_dispositivo(ev, adattatore_per(ev.adattatore), voci, None)
    assert "Pixel 7a" in meta.get("Dispositivo", "")
    assert meta.get("Android", "").startswith("14")


# ---------- iOS: identità da plist di sistema (FFS iOS, che non ha build.prop) ----------
def test_ios_da_plist_versione_modello_e_nome():
    """Da SystemVersion.plist (versione) + preferences.plist (Model + ComputerName) si ricava
    {Dispositivo, Modello, iOS}, con le stesse etichette dei backup iOS."""
    sysver = {"ProductName": "iPhone OS", "ProductVersion": "16.1.2", "ProductBuildVersion": "20B110"}
    prefs = {"Model": "N104AP", "System": {"System": {"ComputerName": "This Is's iPhone"}}}
    assert ios_da_plist(sysver, prefs) == {
        "Dispositivo": "This Is's iPhone",
        "Modello": "N104AP",
        "iOS": "16.1.2 (20B110)",
    }


def test_ios_da_plist_solo_versione():
    """Con il solo SystemVersion.plist esce almeno la versione iOS (senza nome/modello)."""
    assert ios_da_plist({"ProductVersion": "16.1.2"}, {}) == {"iOS": "16.1.2"}


def test_ios_da_plist_vuoto():
    assert ios_da_plist({}, {}) == {}


def test_meta_dispositivo_ios_dal_campione():
    """Integrazione: dal FFS iOS reale la Panoramica ricava versione/modello/nome dai plist di
    sistema (niente build.prop). I due plist si enumerano dal central directory (no inventario)."""
    if not os.path.exists(FFS_IOS):
        pytest.skip("campione FFS iOS assente")
    import zipfile
    from app.motore.facciata import Facciata
    from app.motore.adattatori import adattatore_per
    from app.motore.modello import Voce
    f = Facciata()
    ev = [e for e in f.scopri(FFS_IOS) if e.gestito][0]
    nomi = zipfile.ZipFile(FFS_IOS).namelist()
    membri = [n for n in nomi
              if n.endswith("System/Library/CoreServices/SystemVersion.plist")
              or n.endswith("SystemConfiguration/preferences.plist")]
    voci = [Voce(id=f"p:{m}", evidenza_id=ev.id, percorso=m, tipo="file",
                 sorgente={"tipo": "zip", "membro": m}) for m in membri]
    meta = f._meta_dispositivo(ev, adattatore_per(ev.adattatore), voci, None)
    assert meta.get("iOS", "").startswith("16")
    assert meta.get("Modello")          # codice hardware presente (es. N104AP)
