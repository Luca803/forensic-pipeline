'''
F5 - Granularita' dei record degli artefatti Windows.

Alcuni parser (`amcache`, `srum`, `browser`) ritornano un dict AGGREGATO con liste annidate:
prima diventavano UN solo record (`win_amcache`/`win_srum`/`win_browser`) con le liste dentro
`dati`, quindi non filtrabili/ricercabili come record singoli. Qui si "esplode" ogni sotto-lista
nota in N record con `tipo_record` dedicato (es. `win_amcache_file`, `win_browser_cronologia`),
piu' un record-sommario leggero (liste -> conteggi) che preserva l'aggregato. I parser non
mappati (eventi_log, prefetch, registro...) restano invariati.
'''
from app.motore.estrattori.artefatti_win import _espandi_record


def _tipi(records):
    from collections import Counter
    return Counter(r.tipo_record for r in records)


def test_amcache_esplode_in_file_e_app_piu_sommario():
    rec = {
        "file_eseguiti": [
            {"artefatto": "file_amcache", "nome": "a.exe", "percorso": "c:/a.exe", "registrato": "2024-01-01T10:00:00"},
            {"artefatto": "file_amcache", "nome": "b.exe", "percorso": "c:/b.exe"},
        ],
        "app_installate": [{"artefatto": "app_amcache", "nome": "App", "installato": "2023-05-05T00:00:00"}],
    }
    out = _espandi_record("E", "amcache", 0, 0, rec)
    assert _tipi(out) == {"win_amcache_file": 2, "win_amcache_app": 1, "win_amcache": 1}
    sommario = [r for r in out if r.tipo_record == "win_amcache"][0]
    assert sommario.dati == {"n_file_eseguiti": 2, "n_app_installate": 1}
    f0 = [r for r in out if r.tipo_record == "win_amcache_file"][0]
    assert f0.data == "2024-01-01T10:00:00"       # data presa dal campo 'registrato' dell'elemento


def test_browser_cronologia_porta_il_contesto_di_profilo():
    rec = {"browser": "Chrome", "utente": "mario", "profilo": "Default",
           "cronologia": [{"url": "http://x", "titolo": "X", "ultima": "2024-02-02T12:00:00"}],
           "download": []}
    out = _espandi_record("E", "browser", 0, 0, rec)
    assert _tipi(out) == {"win_browser_cronologia": 1, "win_browser": 1}
    cron = [r for r in out if r.tipo_record == "win_browser_cronologia"][0]
    assert cron.dati["browser"] == "Chrome" and cron.dati["utente"] == "mario"
    assert cron.dati["url"] == "http://x" and cron.data == "2024-02-02T12:00:00"
    somm = [r for r in out if r.tipo_record == "win_browser"][0]
    assert somm.dati == {"browser": "Chrome", "utente": "mario", "profilo": "Default",
                         "n_cronologia": 1, "n_download": 0}


def test_srum_uso_rete_esploso_con_sommario():
    rec = {"uso_rete": [{"artefatto": "uso_rete", "data": "2024-03-03T00:00:00", "app": "chrome"}],
           "n_app_mappate": 3}
    out = _espandi_record("E", "srum", 0, 0, rec)
    assert _tipi(out) == {"win_srum_uso_rete": 1, "win_srum": 1}
    somm = [r for r in out if r.tipo_record == "win_srum"][0]
    assert somm.dati == {"n_app_mappate": 3, "n_uso_rete": 1}


def test_parser_non_mappato_resta_un_solo_record():
    rec = {"programma": "app.exe", "ultima_esecuzione": "2024-04-04T00:00:00", "conteggio": 7}
    out = _espandi_record("E", "prefetch", 0, 0, rec)
    assert len(out) == 1
    assert out[0].tipo_record == "win_prefetch" and out[0].dati == rec
    assert out[0].data == "2024-04-04T00:00:00"
