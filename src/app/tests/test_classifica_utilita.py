'''
F4 - Selettivita' del classificatore di utilita'.

"testo" e' la destinazione di DEFAULT che i lettori (es. E01) assegnano a cio' che non hanno
smistato: significa "da determinare", non "contenuto utile confermato". Marcarlo "utile"
etichetta come utile quasi ogni file generico di un disco, svuotando di significato la categoria.
Qui si fissa: i file generici/indeterminati -> "da_approfondire"; "utile" resta alle categorie
di contenuto reali (documento/immagine/audio_video/contenitore).
'''
from common.classifica_utilita import classifica_utilita


def test_file_generico_indeterminato_non_e_utile():
    # nessuna categoria utile, estensione non nota, destinazione="testo" (default del lettore)
    utilita, _ = classifica_utilita({"nome": "blob.bin", "destinazione": "testo", "dimensione": 4096})
    assert utilita == "da_approfondire"


def test_documento_reale_resta_utile():
    # categoria "documento" dedotta dall'estensione: resta "utile" anche con destinazione="testo"
    utilita, _ = classifica_utilita({"nome": "relazione.pdf", "destinazione": "testo", "dimensione": 4096})
    assert utilita == "utile"


def test_immagine_resta_utile():
    utilita, _ = classifica_utilita({"nome": "foto.jpg", "dimensione": 4096})
    assert utilita == "utile"


def test_rumore_fs_resta_scartabile():
    # i pattern di rumore gia' noti non devono regredire
    utilita, _ = classifica_utilita({"nome": ".DS_Store", "dimensione": 4096})
    assert utilita == "scartabile"
