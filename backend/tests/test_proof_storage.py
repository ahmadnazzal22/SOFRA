import base64, os, tempfile
from app.services import proof_storage as ps

def test_store_and_retrieve(tmp_path, monkeypatch):
    monkeypatch.setenv("SOFRA_PROOF_STORAGE_ROOT", str(tmp_path))
    # reload module-level? module reads env at import; patch module attr
    ps.DEFAULT_ROOT = str(tmp_path)
    pid = ps.store_proof(order_id="o1", courier_id="c1", proof_type="photo", data=b"hello", mime_type="image/png")
    assert pid
    got = ps.get_proof(pid)
    assert got is not None
    data, meta = got
    assert data == b"hello"
    assert meta["sha256"]
    assert meta["size_bytes"] == 5

def test_soft_delete(tmp_path):
    ps.DEFAULT_ROOT = str(tmp_path)
    pid = ps.store_proof(order_id="o1", courier_id="c1", proof_type="sig", data=b"sig", mime_type="image/png")
    assert ps.soft_delete(pid) is True
    assert ps.get_proof(pid) is None

def test_cleanup_expired(tmp_path):
    import json
    from datetime import datetime, timedelta, timezone
    ps.DEFAULT_ROOT = str(tmp_path)
    pid = ps.store_proof(order_id="o1", courier_id="c1", proof_type="photo", data=b"x", mime_type="image/png")
    # force expired
    meta_path = tmp_path / f"{pid}.json"
    meta = json.loads(meta_path.read_text())
    meta["retention_until"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    meta_path.write_text(json.dumps(meta))
    removed = ps.cleanup_expired()
    assert removed >= 1
    assert ps.get_proof(pid) is None
