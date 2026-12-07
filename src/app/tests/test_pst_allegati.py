import os
import pytest

from app.motore import _percorsi
_percorsi.aggiungi_src()
import pst_reader  # noqa: E402

TD = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "test_data"))
PST = os.path.join(TD, "03_email", "nromanoff.pst")


# --- oggetti finti che imitano l'API pypff (così i test non dipendono da un PST reale) ---
class _FakeAtt:
    def __init__(self, nome, size, data=b""):
        self.name = nome
        self._size = size
        self._data = data

    def get_size(self):
        return self._size

    def read_buffer(self, n):
        return self._data[:n]


class _FakeMsg:
    def __init__(self, atts, identifier=0):
        self._atts = list(atts)
        self._id = identifier
        self.number_of_attachments = len(self._atts)

    def get_attachment(self, i):
        return self._atts[i]

    def get_identifier(self):
        return self._id


class _FakeFolder:
    def __init__(self, messaggi=(), sottocartelle=()):
        self._m = list(messaggi)
        self._s = list(sottocartelle)

    def get_number_of_sub_messages(self):
        return len(self._m)

    def get_sub_message(self, i):
        return self._m[i]

    def get_number_of_sub_folders(self):
        return len(self._s)

    def get_sub_folder(self, i):
        return self._s[i]


def test_allegati_restituisce_nome_dimensione_indice():
    """_allegati elenca per ogni allegato nome+dimensione+indice; nome assente -> fallback stabile."""
    pdf = b"%PDF-1.5\n1 0 obj\n<< >>\nendobj\n"
    m = _FakeMsg([_FakeAtt("relazione.docx", 10199, b"PK\x03\x04"), _FakeAtt(None, len(pdf), pdf)])
    n, lista = pst_reader._allegati(m)
    assert n == 2
    assert lista[0]["nome"] == "relazione.docx" and lista[0]["dimensione"] == 10199 and lista[0]["idx"] == 0
    assert lista[1]["idx"] == 1 and lista[1]["dimensione"] == len(pdf)
    # pypff non dà il nome -> fallback; la firma (%PDF) propone l'estensione, così il formato è chiaro
    assert lista[1]["nome"] == "allegato-2.pdf"
    assert "pdf" in (lista[1]["tipo"] or "")


def test_allegati_tipo_e_estensione_dal_campione():
    """Integrazione: sul PST reale l'allegato senza nome (byte 'PK') è riconosciuto zip/office e
    salvato con estensione sensata."""
    if not os.path.exists(PST):
        pytest.skip("campione PST assente")
    import pypff
    f = pypff.file()
    f.open(PST)
    try:
        msg = pst_reader._trova_messaggio(f.get_root_folder(), 2113284)
        _n, lista = pst_reader._allegati(msg)
    finally:
        f.close()
    a0 = lista[0]
    assert "zip" in (a0["tipo"] or "")                 # firma 'PK'
    assert os.path.splitext(a0["nome"])[1] != ""       # ha un'estensione, non più "allegato-N" nudo


def test_trova_messaggio_per_identificatore():
    """_trova_messaggio cerca ricorsivamente il messaggio con quell'identificatore pypff."""
    bersaglio = _FakeMsg([], identifier=2113284)
    radice = _FakeFolder(messaggi=[_FakeMsg([], 1)],
                         sottocartelle=[_FakeFolder(messaggi=[bersaglio])])
    assert pst_reader._trova_messaggio(radice, 2113284) is bersaglio
    assert pst_reader._trova_messaggio(radice, 999999) is None


def test_leggi_allegato_dal_campione():
    """Integrazione: legge i byte reali di un allegato dal PST di test (id noto dal probe)."""
    if not os.path.exists(PST):
        pytest.skip("campione PST assente")
    b = pst_reader.leggi_allegato(PST, 2113284, 0)
    assert len(b) == 10199 and b[:2] == b"PK"       # file office/zip
