"""Test di `common/tempi.py`: serializzazione timestamp ISO-8601 UTC con
precisione sub-secondo preservata SOLO quando presente (politica A), convertitori
centralizzati per le epoche usate nel progetto e gestione robusta di None/overflow.

Import diretto di `common/` (il modulo e' solo stdlib): cosi' il test gira sia col
Python di sistema sia in Docker, senza tirare dentro le librerie forensi.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "common"))
import tempi  # noqa: E402

UTC = datetime.timezone.utc


# --- iso_utc: il serializzatore di base ---
def test_iso_utc_secondo_intero_senza_frazione():
    dt = datetime.datetime(2023, 11, 14, 22, 13, 20, 0, tzinfo=UTC)
    assert tempi.iso_utc(dt) == "2023-11-14T22:13:20Z"


def test_iso_utc_preserva_microsecondi():
    dt = datetime.datetime(2023, 11, 14, 22, 13, 20, 500000, tzinfo=UTC)
    assert tempi.iso_utc(dt) == "2023-11-14T22:13:20.500000Z"


def test_iso_utc_naive_trattato_come_utc():
    dt = datetime.datetime(2023, 11, 14, 22, 13, 20)
    assert tempi.iso_utc(dt) == "2023-11-14T22:13:20Z"


def test_iso_utc_converte_da_altro_fuso():
    tz_plus2 = datetime.timezone(datetime.timedelta(hours=2))
    dt = datetime.datetime(2023, 11, 15, 0, 13, 20, tzinfo=tz_plus2)
    assert tempi.iso_utc(dt) == "2023-11-14T22:13:20Z"


def test_iso_utc_none():
    assert tempi.iso_utc(None) is None


# --- da_unix: secondi dal 1970 ---
def test_da_unix_secondo_intero():
    assert tempi.da_unix(1700000000) == "2023-11-14T22:13:20Z"


def test_da_unix_frazione_preservata():
    assert tempi.da_unix(1700000000.5) == "2023-11-14T22:13:20.500000Z"


def test_da_unix_zero_e_un_istante_reale():
    assert tempi.da_unix(0) == "1970-01-01T00:00:00Z"


def test_da_unix_pre_1970():
    assert tempi.da_unix(-1) == "1969-12-31T23:59:59Z"


def test_da_unix_none():
    assert tempi.da_unix(None) is None


def test_da_unix_overflow_restituisce_none_senza_crash():
    assert tempi.da_unix(10**30) is None
    assert tempi.da_unix(-(10**30)) is None


def test_da_unix_non_numerico_restituisce_none():
    # colonne SQLite dinamiche: un valore di testo non deve far crashare il parser
    assert tempi.da_unix("non-un-numero") is None
    assert tempi.da_unix(object()) is None


# --- convertitori per le altre epoche ---
def test_da_unix_ms():
    assert tempi.da_unix_ms(1700000000000) == "2023-11-14T22:13:20Z"
    assert tempi.da_unix_ms(1700000000500) == "2023-11-14T22:13:20.500000Z"


def test_da_filetime_100ns_dal_1601():
    # ticks = (1700000000 + 11644473600) * 1e7
    assert tempi.da_filetime(133444736000000000) == "2023-11-14T22:13:20Z"
    # +0.5 s = +5_000_000 unita' da 100 ns
    assert tempi.da_filetime(133444736005000000) == "2023-11-14T22:13:20.500000Z"


def test_da_webkit_microsecondi_dal_1601():
    # us = (1700000000 + 11644473600) * 1e6
    assert tempi.da_webkit(13344473600000000) == "2023-11-14T22:13:20Z"
    assert tempi.da_webkit(13344473600500000) == "2023-11-14T22:13:20.500000Z"


def test_da_coredata_secondi_dal_2001():
    # 1700000000 - 978307200 = 721692800
    assert tempi.da_coredata(721692800) == "2023-11-14T22:13:20Z"
    assert tempi.da_coredata(721692800.5) == "2023-11-14T22:13:20.500000Z"


def test_da_mac_absolute_nanosecondi_o_secondi():
    assert tempi.da_mac_absolute(721692800 * 10**9) == "2023-11-14T22:13:20Z"  # ns dal 2001
    assert tempi.da_mac_absolute(721692800) == "2023-11-14T22:13:20Z"          # secondi dal 2001


def test_convertitori_none():
    assert tempi.da_unix_ms(None) is None
    assert tempi.da_filetime(None) is None
    assert tempi.da_webkit(None) is None
    assert tempi.da_coredata(None) is None
    assert tempi.da_mac_absolute(None) is None
