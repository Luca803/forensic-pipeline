'''
Task 1 — `righe_albero` (generatore puro) in common/albero.py.
Stesso import "per nome modulo" degli altri lettori (via _percorsi.aggiungi_src()).
'''
from app.motore import _percorsi
_percorsi.aggiungi_src()
from albero import righe_albero, stampa_albero


def test_righe_albero_struttura_e_tetto():
    voci = [{"percorso": "a/b.txt", "dimensione": 3, "utilita": "utile"},
            {"percorso": "a/c.txt"}]
    righe = list(righe_albero(voci))
    assert any("a/" in r or "a " in r for r in righe)     # la cartella compare
    assert any("b.txt" in r for r in righe) and any("c.txt" in r for r in righe)
    assert any("✓" in r for r in righe)                   # segno utilità sul file 'utile'


def test_stampa_albero_delega_a_righe(capsys):
    voci = [{"percorso": "x/y.txt"}]
    stampa_albero(voci)
    out = capsys.readouterr().out.splitlines()
    assert out == list(righe_albero(voci))                # stessa resa, invariata
