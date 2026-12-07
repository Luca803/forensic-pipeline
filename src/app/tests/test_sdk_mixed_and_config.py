"""Test su input eterogenei (cartella mista + file singolo) e semantica granulare di PipelineConfig."""
import io
import os
import plistlib
import sqlite3
import zipfile

from PIL import Image

from media_readers import interpreta_media, ocr_motori
from tir_tes import ForensicsClient, JobState, PipelineConfig, SearchFilters


def _crea_docx(path):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Docx body</w:t></w:r></w:p></w:body></w:document>")


def _crea_jpeg_con_exif(path):
    img = Image.new("RGB", (32, 32), color="blue")
    exif = Image.Exif()
    exif[0x010F] = "ForensicCam"           # Make
    exif[0x9003] = "2026:05:10 14:30:00"   # DateTimeOriginal
    img.save(path, format="JPEG", exif=exif.tobytes())


def _crea_whatsapp_msgstore_con_wal(dir_path):
    os.makedirs(dir_path, exist_ok=True)
    dbp = os.path.join(dir_path, "msgstore.db")
    con = sqlite3.connect(dbp)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.executescript("""
        CREATE TABLE jid (_id INTEGER PRIMARY KEY, raw_string TEXT);
        CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid_row_id INT);
        CREATE TABLE message (_id INTEGER PRIMARY KEY, chat_row_id INT, timestamp INT, from_me INT, text_data TEXT);
        INSERT INTO jid VALUES (1, '39333000111@s.whatsapp.net');
        INSERT INTO chat VALUES (1, 1);
        INSERT INTO message VALUES (1, 1, 1770000000000, 0, 'WhatsApp committed');
    """)
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.execute("INSERT INTO message VALUES (2, 1, 1770000060000, 1, 'WhatsApp WAL secret body')")
    con.commit()
    con.close()


def _crea_ufdr(path):
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <project>
      <decodedData>
        <model type="InstantMessage">
          <field name="Source"><value>Signal</value></field>
          <field name="Direction"><value>Incoming</value></field>
          <field name="Body"><value>UFDR chat body intact</value></field>
          <field name="TimeStamp"><value>2026-04-01T11:22:33Z</value></field>
          <modelField name="From"><model><field name="Identifier"><value>+39111222</value></field></model></modelField>
        </model>
        <model type="Email">
          <field name="Subject"><value>Report trimestrale</value></field>
          <field name="Body"><value>UFDR email full body intact</value></field>
          <field name="TimeStamp"><value>2026-04-02T09:00:00Z</value></field>
          <modelField name="From"><model><field name="Address"><value>ceo@example.invalid</value></field></model></modelField>
        </model>
        <model type="Call">
          <field name="Direction"><value>Outgoing</value></field>
          <field name="DurationSeconds"><value>45</value></field>
          <modelField name="Parties"><model><field name="Identifier"><value>+39999</value></field></model></modelField>
        </model>
      </decodedData>
    </project>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("report.xml", xml)
        zf.writestr("files/note.txt", b"Allegato UFDR note")


def _crea_itunes_backup_chiaro(bdir):
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, "Info.plist"), "wb") as fh:
        plistlib.dump({"Device Name": "iPhone Test", "Product Type": "iPhone15,2"}, fh)
    # File sms.db hashato nel formato iTunes
    sms_fid = "3d0d7e5fb2ce288813306e4d4636395e047a3d28"
    (os.makedirs(os.path.join(bdir, sms_fid[:2]), exist_ok=True))
    sms_path = os.path.join(bdir, sms_fid[:2], sms_fid)
    scon = sqlite3.connect(sms_path)
    scon.executescript("""
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, date INT, is_from_me INT, handle_id INT, text TEXT, attributedBody BLOB);
        INSERT INTO handle VALUES (1, '+39340111222');
        INSERT INTO message VALUES (1, 795000000, 0, 1, 'iTunes SMS body preserved', NULL);
    """)
    scon.commit()
    scon.close()

    mdb = sqlite3.connect(os.path.join(bdir, "Manifest.db"))
    mdb.execute("CREATE TABLE Files (fileID TEXT, domain TEXT, relativePath TEXT, flags INT, file BLOB)")
    mdb.execute("INSERT INTO Files VALUES (?, ?, ?, 1, NULL)", (sms_fid, "HomeDomain", "Library/SMS/sms.db"))
    mdb.commit()
    mdb.close()


def test_mixed_directory_extract_document_text_false_preserves_communications_and_exif(tmp_path, monkeypatch):
    inp = tmp_path / "mixed_evidence"
    (inp / "docs").mkdir(parents=True)
    (inp / "docs" / "contract.txt").write_text("Confidential merger agreement 2026", encoding="utf-8")
    _crea_docx(inp / "docs" / "memo.docx")
    _crea_jpeg_con_exif(inp / "photo.jpg")
    _crea_whatsapp_msgstore_con_wal(inp / "whatsapp")
    _crea_ufdr(inp / "mobile.ufdr")
    _crea_itunes_backup_chiaro(inp / "iphone_backup")

    # Assicura che ne' Tesseract ne' VLM vengano invocati con extract_media_ocr=False, extract_media_vlm=False
    def boom_ocr(*a, **k):
        raise AssertionError("OCR non deve essere invocato con extract_media_ocr=False")

    def boom_vlm(*a, **k):
        raise AssertionError("VLM non deve essere invocato con extract_media_vlm=False")

    monkeypatch.setattr(ocr_motori.TesseractOCR, "riconosci", boom_ocr)
    monkeypatch.setattr(interpreta_media, "leggi_vlm", boom_vlm)

    client = ForensicsClient(tmp_path / "cases")
    case = client.create_case("Mixed FalseDoc", case_id="mix-nodoc")
    cfg = PipelineConfig(
        extract_document_text=False,
        compute_hashes=True,
        extract_media_ocr=False,
        extract_media_vlm=False,
        extract_app_dbs=True,
        extract_deleted_sqlite=False,
    )
    job = client.start_pipeline(case.case_id, str(inp), cfg)
    done = client.wait_for_job(case.case_id, job.job_id, timeout=30)
    assert done.state == JobState.COMPLETED, done.last_error

    # Verifica che il .docx NON sia stato classificato FFS (zip), bensi' documento sciolto in fs_dir
    evs = client.list_evidence(case.case_id)
    formats = {e.formato for e in evs}
    assert "FFS (zip)" not in formats
    assert "UFDR" in formats
    assert "backup iTunes" in formats
    assert "cartella (file sciolti)" in formats

    # I metadati e gli hash dei documenti sciolti ci sono comunque in voci
    files = client.list_files(case.case_id, limit=500)
    by_path = {f.percorso: f for f in files.items}
    assert "docs/contract.txt" in by_path
    assert by_path["docs/contract.txt"].hash and by_path["docs/contract.txt"].hash.get("sha256")
    assert "docs/memo.docx" in by_path

    # ZERO testo estratto dai documenti (ne' contract.txt ne' memo.docx ne' files/note.txt dell'UFDR)
    assert client.search_records(case.case_id, filters=SearchFilters(tipo_record="testo")).total == 0

    # MA corpi di chat WhatsApp (+WAL!), SMS iTunes, email & IM da UFDR SONO stati estratti!
    msgs = client.search_records(case.case_id, filters=SearchFilters(tipo_record="messaggio"), limit=100)
    texts = {m.dati.get("testo") for m in msgs.items}
    assert "WhatsApp WAL secret body" in texts
    assert "iTunes SMS body preserved" in texts
    assert "UFDR chat body intact" in texts

    emails = client.search_records(case.case_id, filters=SearchFilters(tipo_record="email"))
    assert emails.total == 1 and emails.items[0].dati["corpo"] == "UFDR email full body intact"
    assert client.search_records(case.case_id, filters=SearchFilters(tipo_record="chiamata")).total == 1

    # EXIF & pHash estratti su photo.jpg senza chiamare OCR/VLM
    media = client.search_records(case.case_id, filters=SearchFilters(tipo_record="media"))
    assert any((r.dati.get("exif") or {}).get("Make") == "ForensicCam" and r.dati.get("phash") for r in media.items)


def test_extract_document_text_true_and_standalone_file_and_password_redaction(tmp_path):
    doc = tmp_path / "note_indagine.txt"
    doc.write_text("Documento chiave contenente codicealpha42", encoding="utf-8")

    client = ForensicsClient(tmp_path / "cases")
    case = client.create_case("Single Doc", case_id="single-doc")
    secret_pw = "SUPER_SECRET_PASSWORD_999"
    cfg = PipelineConfig(
        extract_document_text=True,
        extract_app_dbs=False,
        extract_deleted_sqlite=False,
        passwords={"*": secret_pw},
    )
    job = client.start_pipeline(case.case_id, str(doc), cfg)
    done = client.wait_for_job(case.case_id, job.job_id, timeout=20)
    assert done.state == JobState.COMPLETED, done.last_error
    assert done.config.get("password_keys") == ["*"]

    # Il testo del documento e' stato estratto
    res = client.search_records(case.case_id, query="codicealpha42")
    assert res.total == 1 and res.items[0].tipo_record == "testo"

    # Le password non compaiono mai in chiaro su disco (SQLite, job_state.json, case_audit.log)
    for fname in ("caso.sqlite", "job_state.json", "case_audit.log"):
        raw = (open(os.path.join(case.case_dir, fname), "rb")).read()
        assert secret_pw.encode("utf-8") not in raw
