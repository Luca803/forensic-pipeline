from app.ui.stato import (StatoApp, stato_da_scopri, gestite, non_gestite, opzioni_estrazione,
                          categoria_di, categorie_da_conteggi, descrivi_evidenza, nome_caso_univoco,
                          finalizza_annullo, e_cartella_caso, preset_completa, preset_solo_struttura,
                          riassunto_estrazione, vista_predefinita, opzioni_export,
                          righe_tabella, dettaglio, voci_albero, riassunto)
from app.motore.modello import Evidenza


def test_riassunto_estrazione_solo_struttura_vs_estrattori():
    st = StatoApp()
    e = Evidenza(id="e1", percorso="/x", formato="iOS", gestito=True)
    st.evidenze = [e]
    st.selezione = {"e1": set()}
    assert "solo la struttura" in riassunto_estrazione(st).lower()   # niente estrattori
    st.selezione = {"e1": {"media", "testo"}}
    r = riassunto_estrazione(st)
    assert "struttura +" in r.lower() and "media" in r and "testo" in r


def test_vista_predefinita():
    assert vista_predefinita(0) == "Albero"      # 0 record: mostra l'albero, non la tabella vuota
    assert vista_predefinita(5) == "Tabella"


def test_opzioni_export_in_base_al_contenuto():
    opz, default = opzioni_export(10, 0)          # solo struttura nel caso
    assert set(opz) == {"struttura"} and default == "struttura"
    opz, default = opzioni_export(10, 5)          # struttura + contenuto
    assert set(opz) == {"struttura", "contenuto", "entrambi"} and default == "entrambi"


def test_preset_solo_struttura_svuota_e_completa_riempie():
    st = StatoApp()
    e = Evidenza(id="e1", percorso="/x", formato="iOS", gestito=True)
    st.evidenze = [e]; st.conteggi = {"e1": {"testo": 3, "media": 5}}; st.selezione = {"e1": {"testo"}}
    preset_solo_struttura(st);  assert st.selezione["e1"] == set()
    preset_completa(st);        assert st.selezione["e1"] == {"testo", "media"}


def test_stato_da_scopri_divide_gestite_e_non():
    evs = [
        Evidenza(id="1", percorso="a.E01", formato="EWF", gestito=True, adattatore="ewf"),
        Evidenza(id="2", percorso="x.bin", formato="non riconosciuto", gestito=False, motivo="formato ignoto"),
    ]
    st = stato_da_scopri(evs, "/caso")
    assert st.percorso == "/caso" and st.passo == 1 and len(st.evidenze) == 2
    assert [e.id for e in gestite(st)] == ["1"]
    assert [e.id for e in non_gestite(st)] == ["2"]


def test_vlm_media_spento_di_default():
    """Il VLM sui media è OPT-IN: di default l'estrattore 'media' fa solo EXIF/pHash/OCR."""
    st = StatoApp()
    assert st.usa_vlm_media is False
    assert opzioni_estrazione(st)["media"]["usa_vlm"] is False


def test_opzioni_estrazione_inietta_workers_dal_preset():
    """Il preset di pesantezza (default 'bilanciata') si traduce in `workers` per media e testo;
    'leggera' = 1 thread su qualunque macchina; usa_vlm conservato."""
    st = StatoApp(pesantezza="leggera", usa_vlm_media=False)
    opz = opzioni_estrazione(st)
    assert opz["media"]["workers"] == 1 and opz["testo"]["workers"] == 1
    assert opz["media"]["usa_vlm"] is False
    st2 = StatoApp(pesantezza="massima", usa_vlm_media=True)
    opz2 = opzioni_estrazione(st2)
    assert opz2["media"]["workers"] == opz2["testo"]["workers"] >= 1
    assert opz2["media"]["usa_vlm"] is True


def test_descrivi_stima_usa_la_pesantezza():
    """La riga di stima del Resoconto riflette il preset di pesantezza: più thread -> stima minore."""
    from app.ui.stato import descrivi_stima
    conteggi, sel = {"media": 5000}, {"media"}
    leggera = descrivi_stima(conteggi, sel, "leggera")
    massima = descrivi_stima(conteggi, sel, "massima")
    assert leggera and massima and leggera != massima


def test_opzioni_estrazione_inietta_ocr():
    """Il motore OCR scelto (default 'tesseract') arriva alle opzioni dell'estrattore media."""
    st = StatoApp(ocr_engine="tesseract")
    assert opzioni_estrazione(st)["media"]["ocr"] == "tesseract"


def test_motori_ocr_ui_include_tesseract():
    """La lista per il selettore UI contiene sempre Tesseract (default/fallback)."""
    from app.ui.stato import motori_ocr_ui
    valori = [v for v, _etichetta in motori_ocr_ui()]
    assert "tesseract" in valori


def test_hashing_spento_di_default():
    """L'hashing dei file in fase di analisi è OPT-IN: di default l'inventario è veloce (niente
    lettura+hash di ogni file del disco). Si accende dalla checkbox prima di «Analizza»."""
    st = StatoApp()
    assert st.con_hash is False


def _caso_con_parziali(cartella):
    """Crea un caso con 2 record già scritti (simula un'estrazione interrotta a metà) e lo chiude."""
    from app.motore.caso import Caso
    from app.motore.modello import Record
    caso = Caso.crea(cartella, "c")
    caso.aggiungi_record([
        Record(id="r1", evidenza_id="E", tipo_record="messaggio", estrattore="db_app", dati={"testo": "ciao"}),
        Record(id="r2", evidenza_id="E", tipo_record="messaggio", estrattore="db_app", dati={"testo": "mondo"}),
    ])
    return caso


def test_finalizza_annullo_tiene_i_parziali(tmp_path):
    """tieni=True: i dati parziali (già scritti in streaming) restano; il caso si riapre e li contiene."""
    import os
    d = str(tmp_path / "c.caso")
    caso = _caso_con_parziali(d)
    riaperto = finalizza_annullo(caso, d, tieni=True)
    assert os.path.exists(d)                                   # la cartella del caso non è stata cancellata
    assert riaperto is not None                                # torna il caso riaperto
    assert len(riaperto.query(filtri={"tipo_record": "messaggio"}, testo=None)) == 2
    riaperto.chiudi()


def test_finalizza_annullo_scarta(tmp_path):
    """tieni=False: comportamento storico, la cartella del caso viene rimossa e non torna nulla."""
    import os
    d = str(tmp_path / "c.caso")
    caso = _caso_con_parziali(d)
    assert finalizza_annullo(caso, d, tieni=False) is None
    assert not os.path.exists(d)                               # cartella cancellata


def test_e_cartella_caso_riconosce_un_caso_salvato(tmp_path):
    """Riconosce una cartella-caso valida dalla presenza del DB (caso.sqlite): serve ad «Apri caso»
    per non aprire una cartella qualsiasi (che creerebbe un DB vuoto)."""
    import os
    vuota = tmp_path / "vuota"
    vuota.mkdir()
    assert e_cartella_caso(str(vuota)) is False                      # cartella senza caso.sqlite
    assert e_cartella_caso(str(tmp_path / "inesistente")) is False   # percorso inesistente
    assert e_cartella_caso("") is False                              # percorso vuoto
    caso = tmp_path / "c.caso"
    caso.mkdir()
    (caso / "caso.sqlite").write_bytes(b"")                          # basta il file del DB del caso
    assert e_cartella_caso(str(caso)) is True


def test_sottocategorie_e_etichetta_tipo():
    """I sotto-tipi di una categoria (es. Account/Reti: wifi, credenziale, autofill...) con conteggio
    ed etichetta, ordinati per numero: per i chip di secondo livello (filtra/ordina dentro la categoria)."""
    from app.ui.stato import sottocategorie, etichetta_tipo
    conteggi = {"wifi": 7, "credenziale": 895, "autofill": 1957, "account": 2, "bluetooth": 0}
    subs = sottocategorie(conteggi, ["account", "credenziale", "autofill", "wifi", "bluetooth"])
    assert [s["tipo"] for s in subs] == ["autofill", "credenziale", "wifi", "account"]   # per n desc, 0 esclusi
    assert subs[0]["n"] == 1957 and "Autofill" in subs[0]["etichetta"]
    assert sottocategorie({"messaggio": 10}, ["messaggio"]) == []          # un solo sotto-tipo -> niente chip
    assert "Wi-Fi" in etichetta_tipo("wifi") and "Log eventi" in etichetta_tipo("win_eventi_log")


def test_descrivi_stima_riga_e_vuoto():
    from app.ui.stato import descrivi_stima
    conteggi, sel = {"media": 21695, "db_app": 67}, {"media", "db_app"}
    s = descrivi_stima(conteggi, sel, "leggera")             # 1 thread: media domina -> ore
    assert "Stima" in s and "ore" in s and "media" in s
    assert "media" in descrivi_stima(conteggi, sel)          # default (più thread): media domina ancora
    assert descrivi_stima({}, set()) == ""                   # niente selezionato -> niente riga


def test_albero_se_gestibile_salta_gli_inventari_enormi():
    """Un FFS completo ha decine di migliaia di voci: oltre la soglia l'albero NON va reso
    (il webview crolla a disegnare ~125k nodi). Sotto la soglia, albero normale."""
    from app.ui.stato import albero_se_gestibile

    class _V:
        def __init__(self, p):
            self.percorso = p
            self.utilita = None

    poche = [_V(f"cartella/f{i}.txt") for i in range(5)]
    alb, n = albero_se_gestibile(poche, limite=4000)
    assert n == 5 and alb is not None and len(alb) >= 1

    tante = [_V(f"d{i}/f{i}.txt") for i in range(10)]
    alb2, n2 = albero_se_gestibile(tante, limite=4)
    assert n2 == 10 and alb2 is None       # oltre soglia: niente albero


def test_opzioni_estrazione_segue_il_flag():
    st = StatoApp()
    st.usa_vlm_media = True
    assert opzioni_estrazione(st)["media"]["usa_vlm"] is True


def test_categoria_di_mappa_tipi():
    assert categoria_di("messaggio") == "messaggi"
    assert categoria_di("posizione_significativa") == "posizioni"
    assert categoria_di("win_eventi_log") == "sistema"          # artefatti Windows -> Sistema
    assert categoria_di("dispositivo") == "sistema"             # accensioni Android -> Sistema (non uso_app)
    assert categoria_di("tipo_ignoto") == "altro"


def test_descrivi_evidenza_amichevole():
    """Riconoscimento 'umano' dell'evidenza per l'anteprima (emoji + etichetta, suffisso se cifrato)."""
    assert descrivi_evidenza({"adattatore": "ios", "cifrato": False}) == ("📱", "Backup iPhone/iPad (iTunes)")
    assert descrivi_evidenza({"adattatore": "ios_cifrato", "cifrato": True}) == \
        ("📱", "Backup iPhone/iPad (iTunes) · cifrato")
    assert descrivi_evidenza({"adattatore": "ewf"}) == ("💽", "Immagine disco (EWF/E01)")
    assert descrivi_evidenza({"adattatore": "android_ab", "cifrato": True})[0] == "🤖"
    assert descrivi_evidenza({"adattatore": "boh", "formato": "strano"}) == ("📦", "strano")   # fallback


def test_nome_caso_univoco_non_sovrascrive(tmp_path):
    """Ogni analisi -> una cartella caso NUOVA (prima il nome era fisso e i record si accumulavano)."""
    import os
    p1 = nome_caso_univoco("/dati/backup2.ab", str(tmp_path))
    assert p1 == str(tmp_path / "backup2.ab.caso")
    os.makedirs(p1)                                   # ora esiste: il prossimo nome deve cambiare
    p2 = nome_caso_univoco("/dati/backup2.ab", str(tmp_path))
    assert p2 == str(tmp_path / "backup2.ab-2.caso")
    assert nome_caso_univoco("", str(tmp_path)) == str(tmp_path / "caso.caso")   # percorso vuoto -> 'caso'


def test_evidenze_da_caso_ricostruisce_oggetti():
    """Riaprendo un caso, dai dict di leggi_evidenze() si ricostruiscono gli Evidenza
    necessari a rileggere i byte (adattatore/percorso/cifrato) e all'anteprima (id)."""
    from app.ui.stato import evidenze_da_caso
    dicts = [{"id": "E1", "formato": "EWF", "percorso": "/d/a.E01", "cifrato": False,
              "adattatore": "ewf", "meta": {"Modello": "x"}},
             {"id": "E2", "formato": "iOS", "percorso": "/d/b", "cifrato": True,
              "adattatore": "ios_cifrato", "meta": {}}]
    evs = evidenze_da_caso(dicts)
    assert [e.id for e in evs] == ["E1", "E2"]
    e = {x.id: x for x in evs}
    assert e["E1"].adattatore == "ewf" and e["E1"].percorso == "/d/a.E01" and e["E1"].cifrato is False
    assert e["E1"].gestito is True and e["E1"].meta == {"Modello": "x"}   # già estratta -> gestita
    assert e["E2"].cifrato is True and e["E2"].adattatore == "ios_cifrato"


def test_voci_per_evidenza_raggruppa():
    """Le Voce rilette dal caso vanno indicizzate per evidenza, come st.voci (evidenza_id -> [Voce])."""
    from app.ui.stato import voci_per_evidenza
    from app.motore.modello import Voce
    voci = [Voce(id="E1:a", evidenza_id="E1", percorso="a"),
            Voce(id="E1:b", evidenza_id="E1", percorso="b"),
            Voce(id="E2:c", evidenza_id="E2", percorso="c")]
    per = voci_per_evidenza(voci)
    assert set(per) == {"E1", "E2"}
    assert [v.id for v in per["E1"]] == ["E1:a", "E1:b"]
    assert [v.id for v in per["E2"]] == ["E2:c"]


def test_apribile_ed_e_immagine():
    """apribile(): la voce ha un localizzatore byte (sorgente). e_immagine(): è un'immagine."""
    from app.ui.stato import apribile, e_immagine
    from app.motore.modello import Voce
    img = Voce(id="i", evidenza_id="E", percorso="p.jpg", mime="image/jpeg",
               categoria="immagine", sorgente={"tipo": "x"})
    pdf = Voce(id="d", evidenza_id="E", percorso="p.pdf", mime="application/pdf", sorgente={"tipo": "x"})
    cart = Voce(id="c", evidenza_id="E", percorso="dir", tipo="cartella", sorgente=None)
    assert apribile(img) and apribile(pdf)
    assert not apribile(cart)                 # niente sorgente -> non leggibile
    assert e_immagine(img)
    assert not e_immagine(pdf)


def test_allegati_di_normalizza():
    """allegati_di: lista uniforme [{nome,dimensione,idx,tipo}]; tollera il vecchio formato (solo nomi)."""
    from app.ui.stato import allegati_di
    d = {"allegati": [{"nome": "a.pdf", "dimensione": 100, "idx": 0, "tipo": "application/pdf"},
                      {"nome": None, "dimensione": None, "idx": 1}]}
    a = allegati_di(d)
    assert a[0] == {"nome": "a.pdf", "dimensione": 100, "idx": 0, "tipo": "application/pdf"}
    assert a[1]["nome"] == "allegato-2" and a[1]["idx"] == 1 and a[1]["tipo"] is None   # fallback
    assert allegati_di({"allegati": ["x.jpg"]})[0] == {"nome": "x.jpg", "dimensione": None,
                                                       "idx": 0, "tipo": None}
    assert allegati_di({}) == [] and allegati_di(None) == []


def test_dimensione_umana():
    from app.ui.stato import dimensione_umana
    assert dimensione_umana(0) == "0 B"
    assert dimensione_umana(512) == "512 B"
    assert dimensione_umana(10199) == "10,0 KB"       # virgola decimale italiana
    assert dimensione_umana(1048576) == "1,0 MB"
    assert dimensione_umana(None) == "" and dimensione_umana("x") == ""


def test_categoria_evento_plaso_timeline():
    """Gli eventi della super-timeline Plaso hanno una categoria dedicata, distinta dagli eventi calendario."""
    from app.ui.stato import categoria_di, categorie_da_conteggi, ETICHETTE_CATEGORIA
    assert categoria_di("evento_plaso") == "timeline"
    cats = categorie_da_conteggi({"evento_plaso": 5, "messaggio": 2})
    per = {c["chiave"]: c for c in cats}
    assert per["timeline"]["n"] == 5 and per["timeline"]["etichetta"] == ETICHETTE_CATEGORIA["timeline"]


def test_categorie_da_conteggi_raggruppa_e_ordina():
    cats = categorie_da_conteggi({"messaggio": 10, "posizione": 3, "visita": 2,
                                  "win_eventi_log": 100, "win_registro": 5})
    per_chiave = {c["chiave"]: c for c in cats}
    assert per_chiave["posizioni"]["n"] == 5 and set(per_chiave["posizioni"]["tipi"]) == {"posizione", "visita"}
    assert per_chiave["sistema"]["n"] == 105
    chiavi = [c["chiave"] for c in cats]
    assert chiavi.index("messaggi") < chiavi.index("posizioni") < chiavi.index("sistema")


# --- Lente «Cancellati»: marcatura in tabella, dettaglio, albero --------------

def test_righe_tabella_marca_cancellato():
    righe = righe_tabella([
        {"id": "a", "tipo_record": "testo", "estrattore": "estrai_testo", "data": None,
         "dati_json": '{"testo":"x"}', "provenienza_json": None, "cancellato": 1,
         "evidenza_id": "E1", "voce_id": "v1"},
        {"id": "b", "tipo_record": "testo", "estrattore": "estrai_testo", "data": None,
         "dati_json": '{"testo":"y"}', "provenienza_json": None, "cancellato": 0,
         "evidenza_id": "E1", "voce_id": "v2"}])
    a, b = righe
    assert a["_cancellato"] is True and a["descrizione"].startswith("🗑️")
    assert b["_cancellato"] is False and not b["descrizione"].startswith("🗑️")


def test_dettaglio_avviso_se_cancellato():
    _, campi = dettaglio("testo", {"testo": "x", "percorso": "p"}, cancellato=True)
    assert any("CANCELLAT" in str(v).upper() for _, v in campi)


def test_dettaglio_default_senza_avviso():
    _, campi = dettaglio("testo", {"testo": "x", "percorso": "p"})
    assert not any("CANCELLAT" in str(v).upper() for _, v in campi)


def test_voci_albero_marca_cancellato():
    from app.motore.modello import Voce
    alb = voci_albero([
        Voce(id="E:a.txt", evidenza_id="E", percorso="a.txt", tipo="file", cancellato=True),
        Voce(id="E:b.txt", evidenza_id="E", percorso="b.txt", tipo="file", cancellato=False)])
    per_label = {n["label"].split()[-1]: n["label"] for n in alb}
    assert "🗑️" in per_label["a.txt"] and "🗑️" not in per_label["b.txt"]


# --- Carving L3: resa dei file_carvato -----------------------------------------

def test_file_carvato_categoria_e_dettaglio():
    from app.ui.stato import categoria_di
    assert categoria_di("file_carvato") == "cancellati"
    dati = {"tipo": "documento", "estensione": "pdf", "dimensione": 1024, "firma": "pdf",
            "hash": "ab", "file": "carvati/E/f00001.pdf", "possibile_falso_positivo": True}
    _titolo, campi = dettaglio("file_carvato", dati)
    assert any("FALSO POSITIVO" in str(v).upper() for _, v in campi)   # avviso in testa
    assert any("pdf" in str(v).lower() for _, v in campi)


def test_riassunto_file_carvato_leggibile():
    r = riassunto("file_carvato", {"estensione": "jpg", "dimensione": 2048, "tipo": "immagine"})
    assert "jpg" in r.lower() and "recuperat" in r.lower()


def test_evento_biome_categoria():
    from app.ui.stato import categoria_di, ETICHETTE_CATEGORIA
    assert categoria_di("evento_biome") == "attivita"
    assert "Attività" in ETICHETTE_CATEGORIA["attivita"]


def test_evento_knowledgec_categoria():
    from app.ui.stato import categoria_di
    assert categoria_di("evento_knowledgec") == "attivita"       # Biome + KnowledgeC nella stessa «Attività»


def test_riassunto_evento_knowledgec_leggibile():
    r = riassunto("evento_knowledgec", {"stream": "/media/nowPlaying", "app": "com.spotify.client",
                                         "durata_s": 300})
    assert "/media/nowPlaying" in r and "com.spotify.client" in r and "min" in r


def test_dettaglio_evento_knowledgec():
    _titolo, campi = dettaglio("evento_knowledgec", {"stream": "/device/isLocked", "valore": 1,
                               "data": "2024-01-02T10:00:00Z"})
    d = dict(campi)
    assert d.get("Stream") == "/device/isLocked" and d.get("Valore") == 1


def test_riassunto_evento_biome_leggibile():
    r = riassunto("evento_biome", {"categoria_biome": "AppIntent", "stato": "scritto",
                                    "app": "com.toyopagroup.picaboo",
                                    "testo": "com.toyopagroup.picaboo · intents"})
    assert "AppIntent" in r and "com.toyopagroup.picaboo" in r


def test_riassunto_evento_biome_cancellato_marcato():
    r = riassunto("evento_biome", {"categoria_biome": "AppIntent", "stato": "cancellato", "testo": None})
    assert "🗑️" in r and "AppIntent" in r


def test_dettaglio_evento_biome():
    _titolo, campi = dettaglio("evento_biome", {"categoria_biome": "FindMyLocationChange",
                               "stato": "scritto", "data": "2024-01-22T16:55:06Z", "testo": "+19198887386"})
    d = dict(campi)
    assert d.get("Categoria") == "FindMyLocationChange"
    assert d.get("Contenuto") == "+19198887386"
