"""Persistence + tenant isolation for deployment_store (survives restart, legacy-safe)."""
from __future__ import annotations

import os
import tempfile

import pytest


@pytest.fixture()
def store(tmp_path, monkeypatch):
    import v4.inference.deployment_store as ds
    db = tmp_path / "dep.db"
    monkeypatch.setattr(ds, "_USE_PG", False)
    monkeypatch.setattr(ds, "_DB_FILE", str(db))
    monkeypatch.setattr(ds, "_ENSURED", False)
    ds.ensure_table()
    return ds


def _rec(dep_id, org):
    return {
        "deployment_id": dep_id, "model_id": "m", "hf_id": "h", "engine": "vllm",
        "quantisation": "", "gpu_model": "H100", "gpu_count": 1, "provider": "mock",
        "region": "us", "status": "mock", "organization_id": org,
        "created_at": "2026-01-01T00:00:00+00:00", "is_real": False,
    }


def test_save_persists_org_and_scopes_get(store):
    store.save(_rec("dep-a", "orgA"))
    assert store.get("dep-a", organization_id="orgA") is not None
    assert store.get("dep-a", organization_id="orgB") is None   # cross-tenant denied
    assert store.get("dep-a") is not None                        # system read


def test_load_all_scoping(store):
    store.save(_rec("dep-a", "orgA"))
    store.save(_rec("dep-b", "orgB"))
    assert {r["deployment_id"] for r in store.load_all("orgA")} == {"dep-a"}
    assert {r["deployment_id"] for r in store.load_all("orgB")} == {"dep-b"}
    assert {r["deployment_id"] for r in store.load_all()} == {"dep-a", "dep-b"}


def test_legacy_empty_org_never_matches_real_tenant(store):
    store.save(_rec("dep-legacy", ""))  # legacy / unknown owner
    assert store.get("dep-legacy", organization_id="orgA") is None
    assert store.get("dep-legacy") is not None  # system can still see it


def test_org_survives_restart(store, tmp_path, monkeypatch):
    store.save(_rec("dep-a", "orgA"))
    # Simulate process restart: fresh module state pointing at the same DB file.
    import v4.inference.deployment_store as ds
    monkeypatch.setattr(ds, "_ENSURED", False)
    rows = ds.load_all("orgA")
    assert [r["deployment_id"] for r in rows] == ["dep-a"]
    assert rows[0]["organization_id"] == "orgA"


def test_existing_table_upgrade_adds_column(tmp_path, monkeypatch):
    import sqlite3
    import v4.inference.deployment_store as ds
    db = tmp_path / "legacy.db"
    # Create a pre-012 deployments table WITHOUT organization_id.
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE deployments (deployment_id TEXT PRIMARY KEY, status TEXT)"
    )
    conn.execute("INSERT INTO deployments (deployment_id, status) VALUES ('old', 'ready')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(ds, "_USE_PG", False)
    monkeypatch.setattr(ds, "_DB_FILE", str(db))
    monkeypatch.setattr(ds, "_ENSURED", False)
    ds.ensure_table()  # should ALTER-add organization_id

    conn = sqlite3.connect(str(db))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(deployments)").fetchall()}
    conn.close()
    assert "organization_id" in cols
    # Legacy row is '' -> invisible to a real tenant, visible to system.
    assert ds.get("old", organization_id="orgA") is None
    assert ds.get("old") is not None