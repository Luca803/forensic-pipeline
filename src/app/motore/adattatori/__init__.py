'''
Registro degli adattatori. Importare un modulo adattatore lo registra (vedi base.registra).
Man mano che si aggiungono adattatori, aggiungere qui l'import.
'''
from .base import Adattatore, adattatore_per, registra  # noqa: F401
from . import ffs  # noqa: F401
from . import ufdr  # noqa: F401
from . import dfvfs  # noqa: F401
from . import ewf  # noqa: F401
from . import ios  # noqa: F401
from . import android_ab  # noqa: F401
from . import pst  # noqa: F401
from . import fs_dir  # noqa: F401
