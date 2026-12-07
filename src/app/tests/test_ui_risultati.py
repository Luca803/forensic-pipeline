from app.ui.stato import righe_tabella, avanzamento, riassunto, dettaglio, data_it, iso_da_it


class _Lav:
    def __init__(self, p):
        self.progresso = p


def test_avanzamento_percentuale():
    assert avanzamento(_Lav(0.0)) == 0
    assert avanzamento(_Lav(0.5)) == 50
    assert avanzamento(_Lav(1.0)) == 100


def test_righe_tabella_descrizione_leggibile_e_dati():
    q = [{"tipo_record": "messaggio", "estrattore": "db_app", "data": "2025-04-01",
          "dati_json": '{"app": "SMS", "da_me": false, "interlocutore": "3538", "testo": "ciao mondo"}',
          "provenienza_json": '{"db": "mmssms.db"}'}]
    r = righe_tabella(q)[0]
    assert r["tipo"] == "messaggio" and r["estrattore"] == "db_app"
    assert "3538" in r["descrizione"] and "ciao mondo" in r["descrizione"]   # leggibile, non JSON grezzo
    assert r["_dati"]["testo"] == "ciao mondo" and r["_prov"]["db"] == "mmssms.db"   # payload per il dettaglio


def test_riassunto_messaggio_direzione():
    s = riassunto("messaggio", {"app": "SMS", "da_me": True, "interlocutore": "X", "testo": "ehi"})
    assert "→" in s and "X" in s and "ehi" in s


def test_dettaglio_messaggio_type_aware():
    titolo, campi = dettaglio("messaggio",
                              {"app": "SMS", "da_me": True, "interlocutore": "X", "testo": "ciao", "data": "2025"})
    assert "Messaggio" in titolo
    d = dict(campi)
    assert d["Direzione"] == "inviato" and d["Interlocutore"] == "X" and d["Testo"] == "ciao"


def test_dettaglio_chiamata_durata_direzione_data():
    titolo, campi = dettaglio("chiamata", {"numero": "123", "direzione": "uscente",
                                           "durata_s": 125, "data": "2022-11-03T14:20:05Z"})
    d = dict(campi)
    assert d["Direzione"] == "uscente" and d["Numero"] == "123"
    assert d["Durata"] == "2 min 05 s"            # durata_s letta e formattata (prima leggeva 'durata' -> vuota)
    assert d["Data"] == "03/11/2022 14:20"        # data normalizzata e resa in italiano (GG/MM/AAAA)


def test_riassunto_messaggio_media():
    """Un messaggio-media (WhatsApp) mostra icona del tipo + nome file, non resta vuoto."""
    s = riassunto("messaggio", {"app": "WhatsApp", "da_me": False, "interlocutore": "X",
                                "media": "Media/19198887386@s.whatsapp.net/d/0/foto.jpg",
                                "media_tipo": "immagine"})
    assert "WhatsApp" in s and "X" in s and "📷" in s and "foto.jpg" in s


def test_dettaglio_messaggio_media_mostra_percorso():
    titolo, campi = dettaglio("messaggio", {"app": "WhatsApp", "da_me": True, "interlocutore": "X",
                                            "media": "Media/a/b/foto.jpg", "media_tipo": "immagine"})
    d = dict(campi)
    assert "foto.jpg" in str(d.get("Media"))


def test_riassunto_chiamata_usa_durata_s():
    s = riassunto("chiamata", {"numero": "123", "direzione": "entrante", "durata_s": 45})
    assert "entrante" in s and "123" in s and "45 s" in s


def test_riassunto_e_dettaglio_evento_plaso():
    """Un evento della timeline Plaso ha una riga LEGGIBILE (tipo di tempo in italiano + file/oggetto)
    e un dettaglio che spiega cosa significa, col messaggio grezzo di Plaso conservato a parte."""
    d = {"data": "2021-07-22T14:07:31Z",
         "descrizione": r"NTFS:\$MFTMirr File reference: 2-2 Attribute name: $STANDARD_INFORMATION",
         "tipo_tempo": "Content Modification Time", "parser": "mft",
         "origine": r"NTFS:\$MFTMirr", "data_type": "fs:stat"}
    s = riassunto("evento_plaso", d)
    assert "Modifica contenuto" in s          # tipo di tempo tradotto, non la sigla inglese
    assert "$MFTMirr" in s                     # il file/oggetto riconoscibile, non i token criptici
    titolo, campi = dettaglio("evento_plaso", d)
    cc = dict(campi)
    assert "Plaso" in titolo
    assert cc["Parser"] == "mft"
    assert cc["Tipo di tempo"] == "Modifica contenuto"          # tradotto
    assert cc["Data"] == "22/07/2021 14:07"                     # resa italiana
    assert "file system" in cc["Tipo di dato"]                  # famiglia leggibile da fs:stat
    assert "MFTMirr" in cc["Messaggio Plaso"]                   # grezzo conservato
    assert "Nota" in cc                                         # spiegazione in linguaggio semplice


def test_riassunto_email_segnala_allegati():
    """Un'email con allegati si riconosce a colpo d'occhio nella tabella (📎)."""
    con = riassunto("email", {"mittente": "Al", "oggetto": "ciao", "n_allegati": 2})
    senza = riassunto("email", {"mittente": "Al", "oggetto": "ciao", "n_allegati": 0})
    assert "📎" in con and "ciao" in con
    assert "📎" not in senza


def test_dettaglio_generico_elenca_campi():
    titolo, campi = dettaglio("win_prefetch", {"programma": "CALC.EXE", "esecuzioni": 3})
    d = dict(campi)
    assert d.get("Programma") == "CALC.EXE" and d.get("Esecuzioni") == 3


def test_righe_tabella_portano_id_univoco_anche_con_descrizioni_uguali():
    """Due eventi Plaso dello stesso file (tempi MACB diversi) hanno descrizione IDENTICA ma id
    distinti: la riga deve portare l'id univoco, così la tabella lo usa come row_key e continua ad
    aggiornarsi dopo aver mostrato la timeline (altrimenti, con row_key sulla descrizione duplicata,
    Quasar non riconcilia più le righe e cambiare categoria non aggiorna la tabella)."""
    dati = '{"parser": "filestat", "descrizione": "EXT:/x Type: file"}'
    q = [{"id": "X#plaso#0", "tipo_record": "evento_plaso", "estrattore": "plaso",
          "data": "2008-01-01", "dati_json": dati, "provenienza_json": "{}"},
         {"id": "X#plaso#1", "tipo_record": "evento_plaso", "estrattore": "plaso",
          "data": "2008-01-02", "dati_json": dati, "provenienza_json": "{}"}]
    righe = righe_tabella(q)
    assert righe[0]["descrizione"] == righe[1]["descrizione"]          # descrizioni identiche
    assert righe[0]["id"] == "X#plaso#0" and righe[1]["id"] == "X#plaso#1"
    assert len({r["id"] for r in righe}) == 2                          # chiavi di riga univoche


def test_record_cancellato_con_campi_nominati():
    """Tabella nota: i valori sono abbinati al nome di colonna, la fonte è una frase chiara."""
    dati = {"tabella": "sms", "campi": {"address": "3391234567", "body": "ci vediamo"},
            "n_colonne": 2, "fonte": "non_allocato", "valori": ["3391234567", "ci vediamo"]}
    s = riassunto("record_cancellato", dati)
    assert "sms" in s and "address=3391234567" in s and "body=ci vediamo" in s
    titolo, campi = dettaglio("record_cancellato", dati)
    d = dict(campi)
    assert "tabella sms" in titolo
    assert d["address"] == "3391234567" and d["body"] == "ci vediamo"
    assert d["Recuperato da"] == "spazio non allocato"          # non più la chiave grezza 'non_allocato'


def test_record_cancellato_tabella_ignota_resta_leggibile():
    titolo, campi = dettaglio("record_cancellato",
                              {"valori": ["x", "y"], "candidati": ["t1", "t2"], "fonte": "freelist"})
    d = dict(campi)
    assert "non identificata" in titolo
    assert d["Valori"] == ["x", "y"] and d["Tabelle possibili"] == "t1, t2"


def test_record_cancellato_mostra_db_di_provenienza():
    """Nella lista il record cancellato mostra il file .db da cui è stato carvato, così 'tabella
    ignota' resta interpretabile a colpo d'occhio. Senza provenienza: resta come prima."""
    import json
    dati = {"tabella": None, "valori": [None, 1, "OfficeSvcMgrSchedule_492M.xml", 0],
            "candidati": ["Paths", "Blocks"], "n_colonne": 4, "fonte": "non_allocato"}
    prov = {"percorso": "/Program Files/Common Files/microsoft shared/ClickToRun/c2rclient.db"}
    assert riassunto("record_cancellato", dati, prov).startswith("c2rclient.db")
    assert riassunto("record_cancellato", dati).startswith("tabella ignota")   # senza prov: invariato
    righe = righe_tabella([{"id": "d1", "tipo_record": "record_cancellato",
                            "dati_json": json.dumps(dati), "provenienza_json": json.dumps(prov)}])
    assert righe[0]["descrizione"].startswith("c2rclient.db")    # righe_tabella passa la provenienza


def test_riassunto_record_vuoto():
    """Un record senza payload (es. parser di sistema a vuoto) non deve dare descrizione vuota."""
    assert riassunto("win_registro", {}) == "(nessun dato estratto)"


def test_date_italiane_andata_e_ritorno():
    """Resa italiana per la UI e conversione inversa per i filtri (il dato interno resta ISO)."""
    assert data_it("2022-11-03 14:20") == "03/11/2022 14:20"
    assert data_it("2022-11-03") == "03/11/2022"
    assert data_it("") == "" and data_it("non una data") == "non una data"
    assert iso_da_it("03/11/2022") == "2022-11-03"
    assert iso_da_it("3/1/2022") == "2022-01-03"          # tollerante a una cifra
    assert iso_da_it("") == "" and iso_da_it("abc") == ""


def test_dettaglio_errore_chiaro():
    """Un record 'errore' mostra estrattore, file, tipo e messaggio separati (non una riga grezza)."""
    titolo, campi = dettaglio("errore", {"errore": "OperationalError: no such table: workout_activities"},
                              {"percorso": "Health/healthdb.sqlite"}, "db_app")
    d = dict(campi)
    assert "Errore" in titolo
    assert d["Estrattore"] == "db_app" and d["File"] == "Health/healthdb.sqlite"
    assert d["Tipo errore"] == "OperationalError"
    assert d["Messaggio"] == "no such table: workout_activities"
