"""
Test dell'estrattore di evidenza `telegram_desktop`: individua un `tdata` tra le voci (file
`key_datas`), decifra via il modulo puro, emette Record e scrive i media nel caso. Usa file reali su
disco con sorgente `{"tipo":"file"}`, cosi` `leggi_byte` li legge senza un'immagine vera.
"""
import os
import struct
import types

from app.motore import _percorsi
_percorsi.aggiungi_src()
import telegram_desktop  # noqa: E402
from sorgente_byte import leggi_byte  # noqa: E402,F401  (import -> registra il lettore 'file')
from app.motore.estrattori import estrattore  # noqa: E402
import app.motore.estrattori.telegram_desktop  # noqa: E402,F401  (import -> registra l'estrattore)
from app.motore.facciata import Facciata  # noqa: E402

from app.tests.test_telegram_desktop import (  # noqa: E402
    _costruisci_tdata, _costruisci_tdf, _cifra_tdf, _qba, _qba_null, _costruisci_tdef, _PNG,
)


def _tdata_con_media(version=3001014):
    """tdata sintetico con una local key NOTA (per includere un media in cache coerente)."""
    local_key = os.urandom(256)
    salt = os.urandom(32)
    pk = telegram_desktop.deriva_chiave_locale("", salt, version)
    files = {"key_datas": _costruisci_tdf(version, _qba(salt) + _qba(_cifra_tdf(local_key, pk)) + _qba_null())}
    blocchi = struct.pack(">i", telegram_desktop._DBI_USER) + struct.pack(">i", 123) + struct.pack(">I", 2)
    files["0000000000000000s"] = _costruisci_tdf(version, _qba(_cifra_tdf(blocchi, local_key)))
    files["user_data/cache/0/aaa"] = _costruisci_tdef(_PNG, local_key)
    return files


def _voci_e_ad(files, tmp_path):
    radice = tmp_path / "tdata"
    voci = []
    for nome, byte in files.items():
        p = radice / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(byte)
        voci.append(types.SimpleNamespace(percorso=f"tdata/{nome}",
                                          sorgente={"tipo": "file", "path": str(p)}))
    ad = types.SimpleNamespace(
        inventario=lambda e, pw=None, con_hash=True: voci,
        contesto=lambda e, pw=None: ({}, lambda: None),
    )
    return voci, ad


def test_estrattore_emette_record_e_salva_media(tmp_path):
    files = _tdata_con_media()
    voci, ad = _voci_e_ad(files, tmp_path)
    ev = types.SimpleNamespace(id="ev1", percorso=str(tmp_path), adattatore="dfvfs")
    caso = tmp_path / "caso"
    recs = list(estrattore("telegram_desktop").estrai(ev, ad, caso_dir=str(caso)))
    tipi = {r.tipo_record for r in recs}
    assert "telegram_account" in tipi
    assert "telegram_media" in tipi
    assert (caso / "telegram_desktop").exists()


def test_estraibili_offre_solo_con_key_datas():
    f = Facciata()
    ev = types.SimpleNamespace(adattatore="ffs")
    v_si = [types.SimpleNamespace(percorso="x/tdata/key_datas", sorgente=None)]
    v_no = [types.SimpleNamespace(percorso="x/altro.txt", sorgente=None)]
    assert "telegram_desktop" in f.estraibili(ev, v_si)
    assert "telegram_desktop" not in f.estraibili(ev, v_no)


def test_passcode_mancante_record_errore(tmp_path):
    files = _costruisci_tdata({"user_id": 7, "dc": 1}, passcode="segreta")
    voci, ad = _voci_e_ad(files, tmp_path)
    ev = types.SimpleNamespace(id="ev2", percorso=str(tmp_path), adattatore="dfvfs")
    recs = list(estrattore("telegram_desktop").estrai(ev, ad, caso_dir=str(tmp_path / "c2")))
    assert any(r.tipo_record == "errore" for r in recs)
    assert all(r.tipo_record != "telegram_account" for r in recs)
