"""Serializzazione di timestamp a **ISO-8601 UTC**, con la precisione **sub-secondo
preservata solo quando e' presente** nella sorgente (politica A), e convertitori
centralizzati per le epoche usate nel progetto. Solo stdlib: nessuna dipendenza.

Contratto:
- input ``None`` -> ``None``;
- un valore numerico (anche ``0`` o negativo) e' un **istante reale** e viene
  convertito fedelmente (``0``/pre-1970 non sono "assenze": la decisione
  "0 = assente" resta al chiamante, dove serve, col suo guardia-valore);
- valore fuori scala/overflow -> ``None`` (loggato), **mai** un'eccezione.

Formato: ``YYYY-MM-DDTHH:MM:SSZ`` se non c'e' frazione, oppure
``YYYY-MM-DDTHH:MM:SS.ffffffZ`` (microsecondi) se la sorgente ha sub-secondo.

Usa ``EPOCH + timedelta`` (non ``fromtimestamp``) per gestire in modo portabile
anche date pre-1970 e lontane, senza i limiti di piattaforma di ``localtime``.
"""
import datetime
import logging

_log = logging.getLogger("tir_tes.tempi")

UTC = datetime.timezone.utc
_EPOCH = datetime.datetime(1970, 1, 1, tzinfo=UTC)

_OFF_1601 = 11_644_473_600   # secondi tra 1601-01-01 e 1970-01-01 (FILETIME, WebKit)
_SEC_2001 = 978_307_200      # 2001-01-01 in secondi Unix (Apple / Core Data)


def iso_utc(dt):
    """Serializza un ``datetime`` a ISO-8601 UTC (politica A). ``None`` -> ``None``.
    Un ``datetime`` naive e' interpretato come UTC; uno aware e' convertito a UTC."""
    if dt is None:
        return None
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def da_unix(sec):
    """Secondi (int/float) dal 1970-01-01 UTC."""
    if sec is None:
        return None
    try:
        return iso_utc(_EPOCH + datetime.timedelta(seconds=sec))
    except (OverflowError, ValueError, OSError, TypeError) as e:
        _log.warning("timestamp non valido in da_unix(%r): %s", sec, e)
        return None


def da_unix_ms(ms):
    """Millisecondi dal 1970 (Android)."""
    return None if ms is None else da_unix(ms / 1000)


def da_filetime(ticks):
    """Windows FILETIME: unita' da 100 ns dal 1601-01-01 UTC."""
    return None if ticks is None else da_unix(ticks / 10_000_000 - _OFF_1601)


def da_webkit(us):
    """Chrome/WebKit (Chromium): microsecondi dal 1601-01-01 UTC."""
    return None if us is None else da_unix(us / 1_000_000 - _OFF_1601)


def da_coredata(sec):
    """Apple Core Data / CFAbsoluteTime: secondi dal 2001-01-01 UTC."""
    return None if sec is None else da_unix(sec + _SEC_2001)


def da_mac_absolute(v):
    """iOS (es. sms.db): Mac absolute time in NANOSECONDI (iOS 11+) o secondi, dal 2001."""
    if v is None:
        return None
    s = v / 1_000_000_000 if v > 1_000_000_000_000 else v
    return da_coredata(s)
