"""Tests for signing recordings: encrypted storage, hash binding to the
verification code, role-based playback access, portal exposure, retention."""
import asyncio
import hashlib
import io
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("AIRAUTH_MASTER_KEY", "ab" * 32)

import auth as authmod
import db as dbmod
import server
import signstore

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200  # EBML magic + filler


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_FILE", str(tmp_path / "t.db"))
    monkeypatch.setattr(signstore, "STORAGE_DIR", tmp_path / "storage")
    monkeypatch.setattr(signstore, "DOCS_DIR", tmp_path / "storage" / "docs")
    monkeypatch.setattr(signstore, "SIGNED_DIR", tmp_path / "storage" / "signed")
    signstore.init_db()
    return tmp_path


def _setup(db):
    """Business with admin + employee signer, plus an outsider and a
    platform admin. Returns (users dict, code)."""
    admin = signstore.create_user("boss@co.com", authmod.hash_password("password123"),
                                  "Boss", "employer_admin")
    biz = signstore.create_business("Acme", admin["id"])
    admin = signstore.get_user(admin["id"])
    emp = signstore.create_user("e@co.com", authmod.hash_password("password123"),
                                "Emp", "employee", business_id=biz["id"])
    outsider = signstore.create_user("x@other.com", authmod.hash_password("password123"),
                                     "Out", "user")
    platform = signstore.create_user("root@airauth", authmod.hash_password("password123"),
                                     "Root", "platform_admin")
    doc = signstore.create_document(emp["id"], biz["id"], "contract.pdf", "ff" * 32)
    with signstore.get_conn() as conn:
        code = signstore.new_verify_code(conn)
    signstore.create_signature(code, doc["id"], emp["id"], biz["id"],
                               "ff" * 32, True, stamped_sha256="ee" * 32)
    users = {"admin": admin, "emp": signstore.get_user(emp["id"]),
             "outsider": outsider, "platform": platform, "doc": doc}
    return users, code


def _upload(code, user, data=WEBM, content_type="video/webm", duration_ms=5000):
    f = UploadFile(filename="signing.webm", file=io.BytesIO(data),
                   headers=Headers({"content-type": content_type}))
    return asyncio.run(server.upload_recording(code, file=f,
                                               duration_ms=duration_ms,
                                               user=user))


def test_upload_hash_binding_and_encrypted_at_rest(db):
    users, code = _setup(db)
    res = _upload(code, users["emp"])
    assert res["status"] == "recorded"
    assert res["sha256"] == hashlib.sha256(WEBM).hexdigest()
    meta = signstore.get_recording_meta(code)
    assert meta["sha256"] == res["sha256"] and meta["size_bytes"] == len(WEBM)
    # Stored bytes are ciphertext, never the plaintext video.
    nonce, ciphertext = signstore.load_recording_ciphertext(code)
    assert WEBM not in ciphertext
    assert server.vault.decrypt_bytes(nonce, ciphertext,
                                      f"recording:{code}") == WEBM
    # AAD binds ciphertext to its code: transplanting fails decryption.
    with pytest.raises(Exception):
        server.vault.decrypt_bytes(nonce, ciphertext, "recording:AA-OTHER000")


def test_upload_rejects_non_signer_and_duplicates(db):
    users, code = _setup(db)
    with pytest.raises(HTTPException) as e:
        _upload(code, users["admin"])
    assert e.value.status_code == 403
    _upload(code, users["emp"])
    with pytest.raises(HTTPException) as e:
        _upload(code, users["emp"])
    assert e.value.status_code == 409


def test_upload_validation(db):
    users, code = _setup(db)
    with pytest.raises(HTTPException) as e:
        _upload(code, users["emp"], content_type="video/avi")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        _upload(code, users["emp"], data=b"not a video at all")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        _upload(code, users["emp"], duration_ms=999_999)
    assert e.value.status_code == 400


def test_playback_access_control(db):
    users, code = _setup(db)
    _upload(code, users["emp"])
    for allowed in ("emp", "admin", "platform"):
        resp = server.download_recording(code, user=users[allowed])
        assert resp.body == WEBM
        assert resp.media_type == "video/webm"
    with pytest.raises(HTTPException) as e:
        server.download_recording(code, user=users["outsider"])
    assert e.value.status_code == 403


def test_portal_shows_existence_and_hash_only(db):
    users, code = _setup(db)
    before = server.verify_code(code)
    assert before["recording"] == {"present": False, "status": None,
                                   "sha256": None, "recorded_at": None}
    _upload(code, users["emp"])
    after = server.verify_code(code)
    assert after["recording"]["present"] is True
    assert after["recording"]["sha256"] == hashlib.sha256(WEBM).hexdigest()
    assert "ciphertext" not in str(after) and "nonce" not in str(after)


def test_unavailable_marker(db):
    users, code = _setup(db)
    res = server.recording_unavailable(
        code, server.RecordingUnavailableIn(reason="draw mode"),
        user=users["emp"])
    assert res["status"] == "unavailable"
    portal = server.verify_code(code)
    assert portal["recording"]["present"] is False
    assert portal["recording"]["status"] == "unavailable"
    with pytest.raises(HTTPException) as e:
        server.download_recording(code, user=users["emp"])
    assert e.value.status_code == 404


def test_retention_expiry_destroys_bytes_keeps_hash(db):
    users, code = _setup(db)
    _upload(code, users["emp"])
    with signstore.get_conn() as conn:
        conn.execute("UPDATE signing_recordings SET expires_at = ?"
                     " WHERE code = ?", ("2000-01-01T00:00:00+00:00", code))
        conn.commit()
    assert signstore.purge_expired_recordings() == 1
    meta = signstore.get_recording_meta(code)
    assert meta["status"] == "expired"
    assert meta["sha256"] == hashlib.sha256(WEBM).hexdigest()
    assert signstore.load_recording_ciphertext(code) is None
    portal = server.verify_code(code)
    assert portal["recording"]["present"] is False
    assert portal["recording"]["status"] == "expired"


def test_delete_document_deletes_recording(db):
    users, code = _setup(db)
    _upload(code, users["emp"])
    signstore.delete_document(users["doc"]["id"])
    assert signstore.get_recording_meta(code) is None
    assert signstore.get_signature_by_code(code) is None
