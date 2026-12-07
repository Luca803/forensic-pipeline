'''
`Lavoro`: un'estrazione eseguita in un thread di sfondo, così la UI resta reattiva.
Espone stato/progresso/messaggio/copertura; `avvia()` lo lancia, `attendi()` lo aspetta.
'''
import threading


class Lavoro:
    def __init__(self, funzione):
        self._funzione = funzione            # funzione(lav) che aggiorna progresso/messaggio/copertura
        self.stato = "pronto"                # pronto | in_corso | finito | errore | annullato
        self.progresso = 0.0                 # 0.0 .. 1.0
        self.messaggio = ""
        self.copertura = {}
        self.errore = None
        self.annullato = False               # annullo cooperativo: la funzione lo controlla e si ferma
        self._thread = None

    def annulla(self):
        self.annullato = True

    def avvia(self):
        self.stato = "in_corso"
        self._thread = threading.Thread(target=self._esegui, daemon=True)
        self._thread.start()
        return self

    def _esegui(self):
        try:
            self._funzione(self)
            if self.annullato:              # fermato su richiesta: non è "finito"
                self.stato = "annullato"
            else:
                self.progresso = 1.0
                self.stato = "finito"
        except Exception as e:              # un imprevisto non deve lasciare il Lavoro "in_corso"
            self.errore = f"{type(e).__name__}: {e}"
            self.stato = "errore"

    def attendi(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)
        return self
