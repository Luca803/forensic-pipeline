from app.motore.modello import normalizza_voce


def test_normalizza_voce_da_schema_leggero():
    v = normalizza_voce({"percorso": "a/b.db", "tipo": "file", "dimensione": 10,
                         "sorgente": {"tipo": "zip", "membro": "a/b.db"},
                         "utilita": "da_approfondire"}, evidenza_id="E1")
    assert v.evidenza_id == "E1" and v.percorso == "a/b.db" and v.sorgente["tipo"] == "zip"


def test_normalizza_voce_da_schema_e01():
    v = normalizza_voce({"percorso": "/Windows", "tipo_voce": "cartella", "dimensione": None,
                         "utilita": None}, evidenza_id="E1")
    assert v.tipo == "cartella" and v.sorgente is None
