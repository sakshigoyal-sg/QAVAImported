"""G2-13: malware/content scanning on uploads (core/upload_scan.py).

EICAR check is always on (zero dependencies). ClamAV is optional
(ENABLE_CLAMAV_SCAN=true, needs a real clamscan/clamdscan binary on PATH —
not installed in this environment, so those paths are tested via a fake
binary on PATH rather than a real scan).
"""
import io
import zipfile

import pytest

from core.document_parser import DocumentParseError, validate_upload
from core.upload_scan import EICAR_SIGNATURE, UnsafeUploadContentError, scan_upload, scan_upload_file


def test_clean_content_passes():
    scan_upload(b"perfectly ordinary document text", filename="doc.txt")


def test_eicar_signature_is_rejected():
    with pytest.raises(UnsafeUploadContentError):
        scan_upload(b"some header bytes " + EICAR_SIGNATURE, filename="eicar.txt")


def test_eicar_signature_rejected_from_disk(tmp_path):
    p = tmp_path / "eicar.com"
    p.write_bytes(EICAR_SIGNATURE)
    with pytest.raises(UnsafeUploadContentError):
        scan_upload_file(str(p), filename="eicar.com")


def test_clamav_disabled_by_default_is_a_no_op(monkeypatch):
    monkeypatch.delenv("ENABLE_CLAMAV_SCAN", raising=False)
    # Should not raise and should not even look for a binary.
    scan_upload(b"clean", filename="x.txt")


def test_clamav_missing_binary_degrades_to_eicar_only(monkeypatch, caplog):
    monkeypatch.setenv("ENABLE_CLAMAV_SCAN", "true")
    monkeypatch.setattr("core.upload_scan._find_clamav_binary", lambda: None)
    scan_upload(b"clean content, no clamscan installed", filename="x.txt")  # does not raise


def test_clamav_flags_content_when_binary_reports_virus(monkeypatch, tmp_path):
    fake = tmp_path / "fake_clamscan.py"
    fake.write_text("import sys; sys.exit(1)\n")
    monkeypatch.setenv("ENABLE_CLAMAV_SCAN", "true")
    monkeypatch.setattr("core.upload_scan._find_clamav_binary", lambda: "python3")
    import subprocess as _sp
    real_run = _sp.run

    def fake_run(args, **kwargs):
        return real_run(["python3", str(fake)], **kwargs)

    monkeypatch.setattr("core.upload_scan.subprocess.run", fake_run)
    with pytest.raises(UnsafeUploadContentError):
        scan_upload(b"anything", filename="x.txt")


def test_clamav_errors_degrade_gracefully_not_block_upload(monkeypatch, tmp_path):
    fake = tmp_path / "fake_clamscan.py"
    fake.write_text("import sys; sys.exit(2)\n")
    monkeypatch.setenv("ENABLE_CLAMAV_SCAN", "true")
    monkeypatch.setattr("core.upload_scan._find_clamav_binary", lambda: "python3")
    import subprocess as _sp
    real_run = _sp.run

    def fake_run(args, **kwargs):
        return real_run(["python3", str(fake)], **kwargs)

    monkeypatch.setattr("core.upload_scan.subprocess.run", fake_run)
    scan_upload(b"anything", filename="x.txt")  # exit 2 (scan error) does not block the upload


def test_document_parser_validate_upload_rejects_eicar_payload():
    # ZIP_STORED (no compression) so the EICAR bytes appear verbatim in the
    # archive — scan_upload looks at the raw upload bytes, same as a real
    # AV engine scanning the file as delivered, not its inflated contents.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("word/document.xml", EICAR_SIGNATURE)
    data = buf.getvalue()
    with pytest.raises(DocumentParseError):
        validate_upload("fdd.docx", data)
