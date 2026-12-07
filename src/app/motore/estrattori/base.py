'''
Interfaccia comune degli estrattori e registro per nome.
Un estrattore riceve le `Voce` di un'evidenza e il suo contesto aperto, e produce `Record`
(elementi estratti) leggendo i byte via il contratto `leggi_byte`. Un elemento che fallisce
diventa un Record 'errore' e l'estrazione prosegue (isolamento per-elemento).
'''
from ..modello import Record


class Estrattore:
    nome = ""

    def applicabile(self, voce):
        return False

    def estrai(self, voci, ctx, evidenza):
        """Iterator[Record]. Da ridefinire."""
        return iter(())


def errore_record(evidenza, voce, estrattore, exc, n):
    prefisso = voce.id if voce is not None else evidenza.id
    return Record(id=f"{prefisso}#{estrattore}#err{n}", evidenza_id=evidenza.id,
                  voce_id=(voce.id if voce else None), tipo_record="errore", estrattore=estrattore,
                  provenienza={"percorso": (voce.percorso if voce else None)},
                  dati={"errore": f"{type(exc).__name__}: {exc}"})


_REGISTRO = {}


def registra(estrattore):
    _REGISTRO[estrattore.nome] = estrattore


def estrattore(nome):
    return _REGISTRO.get(nome)


def tutti():
    return list(_REGISTRO.values())
