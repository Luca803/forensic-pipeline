'''
Interfaccia comune degli adattatori e registro per nome.
Un adattatore traduce UN tipo di evidenza: sa costruirne l'inventario (albero di `Voce`) e
aprirne il contesto per leggere i byte in estrazione. Non contiene logica forense nuova:
richiama le funzioni pure dei lettori esistenti e normalizza l'output.
'''
from abc import ABC, abstractmethod


class Adattatore(ABC):
    nome: str = ""
    formati: set = set()

    @abstractmethod
    def inventario(self, evidenza, password=None, con_hash=True):
        """Restituisce la lista di `Voce` dell'evidenza. `con_hash`: calcolare gli hash dei file
        (lento, legge ogni file) o no; rilevante solo per gli adattatori di dischi (es. `ewf`)."""

    def contesto(self, evidenza, password=None):
        """(ctx, chiudi) per leggere i byte in estrazione. Default: non supportato."""
        raise NotImplementedError(f"{self.nome}: contesto non disponibile")

    def fs_tsk(self, evidenza, password=None):
        """(img, [partizioni]) per gli artefatti Windows (solo adattatori di dischi); altrimenti None."""
        return None


_REGISTRO = {}


def registra(adattatore):
    _REGISTRO[adattatore.nome] = adattatore


def adattatore_per(nome):
    """Istanza dell'adattatore registrato con quel nome, o None se non c'è."""
    return _REGISTRO.get(nome)
