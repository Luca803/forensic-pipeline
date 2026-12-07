'''
F10 - Barra di progresso pesata sul costo.

Il progresso contava 1 per "item" (1 per voce o 1 per estrattore): ma un item `cancellati`/`plaso`
costa minuti e un item `media` frazioni di secondo, quindi la barra si impennava e si bloccava.
Qui il modello di costo gia' esistente (`motore/stima.costo_passo`) pesa la percentuale: si
accumulano `total_weight`/`processed_weight` (il peso stimato in secondi di ogni passo) in parallelo
agli item, e `status_from_row` calcola `progress_percent` dai pesi quando presenti, con fallback
agli item per compatibilita'.
'''
from app.sdk.jobs import status_from_row
from app.sdk.pipeline import _peso_voce, _peso_blocco


def _row(**kw):
    base = {"job_id": "J", "state": "RUNNING", "phase": "EXTRACTION",
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}
    base.update(kw)
    return base


def test_progress_percent_usa_i_pesi_quando_presenti():
    # 999/1000 item = 99.9%, ma pesato 20/100 = 20%: la barra riflette il lavoro vero, non i passi
    st = status_from_row("c", _row(total_items=1000, processed_items=999,
                                   total_weight=100.0, processed_weight=20.0))
    assert st.progress_percent == 20.0


def test_progress_percent_fallback_su_item_senza_pesi():
    st = status_from_row("c", _row(total_items=4, processed_items=1))
    assert st.progress_percent == 25.0


def test_media_e_cancellati_pesano_piu_di_db_app():
    assert _peso_voce("media", 1) > _peso_voce("db_app", 1)
    assert _peso_voce("cancellati", 1) > _peso_voce("db_app", 1)


def test_estrattore_evidenza_pesa_molto_piu_di_una_voce():
    # plaso (super-timeline dell'intera immagine) pesa molto piu' di una singola voce media
    assert _peso_blocco("plaso", [], 1) > 100 * _peso_voce("media", 1)
