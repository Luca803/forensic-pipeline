'''
Task 1 — carving_runner: processo esterno blkls -> foremost. Niente foremost reale:
subprocess/which finti via monkeypatch; i file "carvati" sono file veri su tmp_path.
'''
import types
import base64
import shutil

import pytest

from app.motore import _percorsi
_percorsi.aggiungi_src()
import carving_runner as cr  # noqa: E402

# JPEG reale 8x8 (Pillow), incapsulato per il test "vero" con foremost installato.
_JPEG_B64 = ("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
             "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy"
             "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAIAAgDASIA"
             "AhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQA"
             "AAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3"
             "ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWm"
             "p6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEA"
             "AwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSEx"
             "BhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElK"
             "U1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3"
             "uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDkKKKK"
             "8U/TD//Z")


def test_disponibilita_locale(monkeypatch):
    monkeypatch.delenv("CARVING_FOREMOST", raising=False)
    monkeypatch.delenv("CARVING_BLKLS", raising=False)
    monkeypatch.setattr(cr.shutil, "which", lambda n: f"/usr/bin/{n}")   # blkls + foremost presenti
    assert cr.disponibilita() == ("locale", "/usr/bin/foremost")


def test_disponibilita_senza_foremost(monkeypatch):
    monkeypatch.delenv("CARVING_FOREMOST", raising=False)
    monkeypatch.delenv("CARVING_DOCKER_IMAGE", raising=False)
    monkeypatch.setattr(cr.shutil, "which",
                        lambda n: "/usr/bin/blkls" if n == "blkls" else None)   # foremost/docker assenti
    assert cr.disponibilita() is None


def test_disponibilita_niente_docker_mode(monkeypatch):
    # Anche con Docker + immagine presenti, senza foremost LOCALE il carving NON si offre:
    # la modalità docker-run lato host non è implementata, non va offerta rotta.
    monkeypatch.setenv("CARVING_BLKLS", "/usr/bin/blkls")
    monkeypatch.delenv("CARVING_FOREMOST", raising=False)
    monkeypatch.setenv("CARVING_DOCKER_IMAGE", "forense/img")
    monkeypatch.setattr(cr.shutil, "which", lambda n: "/usr/bin/docker" if n == "docker" else None)
    monkeypatch.setattr(cr, "_docker_ha_immagine", lambda d, i: True, raising=False)
    assert cr.disponibilita() is None


def test_blkls_offset_in_settori(monkeypatch, tmp_path):
    monkeypatch.setenv("CARVING_BLKLS", "/usr/bin/blkls")
    visti = {}

    class FakeProc:
        def __init__(self, cmd):
            visti["cmd"] = cmd
            import io
            self.stdout = io.BytesIO(b"byte-non-allocati")
            self.stderr = io.BytesIO(b"")
            self.returncode = 0

        def communicate(self, timeout=None):
            return b"", b""

        def kill(self):
            pass

    monkeypatch.setattr(cr.subprocess, "Popen", lambda cmd, **k: FakeProc(cmd))
    dest = str(tmp_path / "u.raw")
    out = cr.estrai_non_allocato("/img/disk.raw", 1024 * 1024, dest)       # 1 MiB = 2048 settori
    assert out == dest
    assert "-o" in visti["cmd"] and "2048" in visti["cmd"]                 # offset in SETTORI, non byte
    assert "-b" in visti["cmd"] and "--" in visti["cmd"]


def test_carva_cammina_outdir_e_rispetta_tetto(monkeypatch, tmp_path):
    monkeypatch.setenv("CARVING_FOREMOST", "/usr/bin/foremost")
    out = tmp_path / "out"
    (out / "jpg").mkdir(parents=True)
    for i in range(3):
        (out / "jpg" / f"{i:08}.jpg").write_bytes(b"\xff\xd8\xff" + bytes(20))
    (out / "audit.txt").write_text("foremost audit\n")
    monkeypatch.setattr(cr.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(returncode=0))   # foremost no-op
    files = list(cr.carva(str(tmp_path / "u.raw"), str(out), cr.TIPI, tetto=2))
    assert len(files) == 2                                                  # tetto=2, audit.txt escluso
    assert all(f["estensione"] == "jpg" and f["tipo"] == "immagine" for f in files)
    assert all(f["dimensione"] > 0 for f in files)


@pytest.mark.skipif(not (shutil.which("foremost") and shutil.which("blkls")),
                    reason="foremost/blkls non installati (test di integrazione reale)")
def test_carva_reale_recupera_jpeg(tmp_path):
    # Esegue foremost DAVVERO con cr.TIPI: se la lista contiene un tipo che foremost non conosce
    # (es. sqlite/txt), foremost rifiuta il comando e non carva nulla -> questo test lo intercetta.
    jpeg = base64.b64decode(_JPEG_B64)
    u = tmp_path / "u.raw"
    u.write_bytes(b"\x00" * 1024 + jpeg + b"\xab" * 1024)       # JPEG tra byte spazzatura
    files = list(cr.carva(str(u), str(tmp_path / "out"), cr.TIPI, tetto=10))
    assert any(f["estensione"] == "jpg" for f in files)         # foremost accetta cr.TIPI e lo recupera
