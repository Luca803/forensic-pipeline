'''
F9a - Arricchimento `contatto` su messaggi/chiamate dalla rubrica.

Ogni DB e' parsato in isolamento: i messaggi salvano solo `interlocutore` grezzo (numero/JID),
le chiamate iOS solo `numero`, pur essendoci la rubrica tra i contatti estratti. Qui si costruisce
una rubrica {numero_normalizzato|email -> nome} dai record `contatto` e si popola `contatto` sui
record messaggio/chiamata che ne sono privi, con join sulle ultime ~9 cifre (o email esatta).
Funzione pura `arricchisci_contatti(records)`: muta i record in place e li restituisce.
'''
from app.motore import _percorsi

_percorsi.aggiungi_src()
import parsing_app  # noqa: E402


def test_messaggio_riceve_il_nome_dal_contatto():
    recs = [
        {"artefatto": "contatto", "nome": "Mario Rossi", "recapiti": ["+39 333 1234567"]},
        {"artefatto": "messaggio", "app": "WhatsApp", "interlocutore": "393331234567@s.whatsapp.net",
         "testo": "ciao"},
    ]
    parsing_app.arricchisci_contatti(recs)
    assert recs[1].get("contatto") == "Mario Rossi"


def test_chiamata_ios_riceve_il_nome():
    recs = [
        {"artefatto": "contatto", "nome": "Anna", "recapiti": ["3339998877"]},
        {"artefatto": "chiamata", "numero": "+39 333 999 88 77", "durata_s": 10},
    ]
    parsing_app.arricchisci_contatti(recs)
    assert recs[1].get("contatto") == "Anna"


def test_match_per_email():
    recs = [
        {"artefatto": "contatto", "nome": "Ufficio", "recapiti": ["Info@Example.COM"]},
        {"artefatto": "messaggio", "app": "iMessage", "interlocutore": "info@example.com", "testo": "x"},
    ]
    parsing_app.arricchisci_contatti(recs)
    assert recs[1].get("contatto") == "Ufficio"


def test_nessun_match_non_inventa_contatto():
    recs = [
        {"artefatto": "contatto", "nome": "Mario", "recapiti": ["3331234567"]},
        {"artefatto": "messaggio", "interlocutore": "395550000000@s.whatsapp.net", "testo": "x"},
    ]
    parsing_app.arricchisci_contatti(recs)
    assert "contatto" not in recs[1] or recs[1].get("contatto") is None


def test_non_sovrascrive_contatto_esistente():
    # la chiamata Android porta gia' 'contatto' dal join nativo del calllog: non va clobberato
    recs = [
        {"artefatto": "contatto", "nome": "Rubrica", "recapiti": ["3331234567"]},
        {"artefatto": "chiamata", "numero": "3331234567", "contatto": "Nome Nativo"},
    ]
    parsing_app.arricchisci_contatti(recs)
    assert recs[1].get("contatto") == "Nome Nativo"
