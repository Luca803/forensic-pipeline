'''
Registro degli estrattori. Importare un modulo estrattore lo registra (vedi base.registra).
'''
from .base import Estrattore, estrattore, tutti, registra  # noqa: F401
from . import testo  # noqa: F401
from . import media  # noqa: F401
from . import db_app  # noqa: F401
from . import cancellati  # noqa: F401
from . import artefatti_win  # noqa: F401
from . import plaso  # noqa: F401
from . import carving  # noqa: F401
from . import telegram_desktop  # noqa: F401
from . import ufdr_report  # noqa: F401
