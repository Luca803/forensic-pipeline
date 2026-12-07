"""Eccezioni tipizzate dell'SDK Python ``tir_tes``."""


class TirTesError(Exception):
    """Eccezione base dell'SDK tir-tes."""


class CaseNotFoundError(TirTesError):
    """Il caso richiesto non esiste nel workspace configurato."""


class CaseExistsError(TirTesError):
    """Esiste gia' un caso con lo stesso case_id."""


class JobNotFoundError(TirTesError):
    """Il job richiesto non esiste nel caso."""


class JobStateError(TirTesError):
    """Operazione non valida nello stato corrente del job."""


class JobConflictError(TirTesError):
    """Esiste gia' un job attivo per il caso specificato."""


class InvalidPathError(TirTesError):
    """Percorso o identificatore non valido o fuori dalle radici consentite."""


class AuthenticationError(TirTesError):
    """Credenziali API mancanti o non valide."""
