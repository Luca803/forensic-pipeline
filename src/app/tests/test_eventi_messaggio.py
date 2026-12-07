'''
F9c - Messaggio leggibile per i record di Event Log Windows.

libevt/libevtx danno event_id + sorgente + inserti grezzi (`stringhe`), ma non il testo del
messaggio (sta nelle message-DLL del provider). Qui una tabella di template per i (sorgente,
event_id) piu' frequenti compone un `messaggio` leggibile dagli inserti; per gli altri un
fallback generico. Il campo si propaga da solo nel record tramite artefatti_win.py.
'''
from app.motore import _percorsi

_percorsi.aggiungi_src()
from eventi_log import messaggio_evento  # noqa: E402

# inserti tipici di un 4624 (logon riuscito): ...TargetUserName[5], TargetDomainName[6], LogonType[8]
_S_4624 = ["S-1-0-0", "WIN10$", "CORP", "0x3e7", "S-1-5-21-x", "mario", "CORP", "0x1a2b", "2"]
_S_4625 = ["S-1-0-0", "-", "-", "0x0", "S-1-0-0", "anna", "CORP", "0xc000006d", "%%2313", "0xc0000064", "3"]


def test_4624_accesso_riuscito():
    m = messaggio_evento("Microsoft-Windows-Security-Auditing", 4624, _S_4624)
    assert "Accesso riuscito" in m and "CORP\\mario" in m and "2" in m


def test_4625_accesso_fallito():
    m = messaggio_evento("Microsoft-Windows-Security-Auditing", 4625, _S_4625)
    assert "FALLITO" in m and "CORP\\anna" in m


def test_7045_nuovo_servizio():
    m = messaggio_evento("Service Control Manager", 7045, ["MioServizio", "C:\\svc.exe", "kernel", "auto"])
    assert "Nuovo servizio installato" in m and "MioServizio" in m and "C:\\svc.exe" in m


def test_6005_avvio_eventlog():
    m = messaggio_evento("EventLog", 6005, [])
    assert "Event Log" in m


def test_stesso_id_altra_sorgente_non_applica_il_template():
    # 4624 ma sorgente diversa: niente template di logon, solo fallback generico
    m = messaggio_evento("Qualcos'altro", 4624, _S_4624)
    assert "Accesso riuscito" not in m
    assert "4624" in m


def test_id_sconosciuto_fallback_generico():
    m = messaggio_evento("Application", 9999, ["x"])
    assert m and "9999" in m
