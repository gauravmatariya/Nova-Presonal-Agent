"""Offline tests for Supabase global schema, cloud sync, RBAC, devices, and Mongo bridge."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

_BACKEND_DIR = str(Path(__file__).resolve().parents[1])
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from modules.cloud.supabase_sync import (
    MongoAnalyticsBridge,
    OwnerAccessDenied,
    SupabaseSyncClient,
    decrypt_sync_payload,
    encrypt_sync_payload,
)


def _seed_local_profile_db(profile_dir: Path) -> None:
    db_path = profile_dir / "nova_memory.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE user_facts (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                data_type TEXT DEFAULT 'general'
            );
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp REAL NOT NULL
            );
            CREATE TABLE nova_projects (
                project_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                current_state TEXT DEFAULT 'CREATED'
            );
            """
        )
        conn.execute("INSERT INTO user_facts VALUES ('favorite_color', 'navy blue', 'preference')")
        conn.execute("INSERT INTO user_facts VALUES ('wifi_password', '[ENCRYPTED]', 'secret')")
        conn.execute(
            "INSERT INTO messages (session, role, content, timestamp) VALUES ('s1', 'user', 'Remember my coffee preference', 1.0)"
        )
        conn.execute(
            "INSERT INTO messages (session, role, content, timestamp) VALUES ('s1', 'assistant', 'Saved your preference.', 2.0)"
        )
        conn.execute("INSERT INTO nova_projects VALUES ('proj_1', 'Portfolio Site', 'RUNNABLE')")
        conn.commit()
    finally:
        conn.close()


def test_offline_fallback_and_dynamic_profile_scoping(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    prof_a = tmp_path / "profile_a"
    prof_b = tmp_path / "profile_b"
    prof_a.mkdir()
    prof_b.mkdir()
    _seed_local_profile_db(prof_a)

    monkeypatch.setenv("NOVA_USER_DATA", str(prof_a))
    client = SupabaseSyncClient()
    assert client.is_configured is False
    assert client.mode == "offline_local"

    preview_a = client.preview_local_to_cloud_migration()
    assert preview_a["facts_count"] == 1
    assert preview_a["fact_keys"] == ["favorite_color"]
    assert preview_a["excluded_secrets_count"] == 1
    assert preview_a["messages_count"] == 2
    assert preview_a["projects_count"] == 1
    assert preview_a["opt_in_required"] is True

    # Switching NOVA_USER_DATA dynamically isolates profile_b without stale state
    monkeypatch.setenv("NOVA_USER_DATA", str(prof_b))
    preview_b = client.preview_local_to_cloud_migration()
    assert preview_b["facts_count"] == 0
    assert preview_b["messages_count"] == 0
    assert preview_b["projects_count"] == 0


def test_owner_rbac_rejects_normal_user_and_forged_claims(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))

    client = SupabaseSyncClient()
    client.register_offline_user(user_id="user-1", access_token="tok-user-1", role="user", display_name="User One")
    client.register_offline_user(user_id="owner-1", access_token="tok-owner-1", role="owner", display_name="Owner")
    client.register_offline_user(
        user_id="deleted-owner",
        access_token="tok-del-owner",
        role="owner",
        deleted_at="2026-01-01T00:00:00Z",
    )

    with pytest.raises(OwnerAccessDenied) as exc_missing:
        client.verify_owner_access(access_token="")
    assert exc_missing.value.status_code == 403
    assert isinstance(exc_missing.value, PermissionError)

    # Normal user CANNOT self-promote via client-supplied role/email/phone claims
    with pytest.raises(OwnerAccessDenied) as exc_user:
        client.verify_owner_access(
            access_token="tok-user-1",
            role="owner",
            claimed_role="owner",
            email="spoofed@example.com",
            phone="+10000000000",
        )
    assert exc_user.value.status_code == 403

    with pytest.raises(OwnerAccessDenied):
        client.get_owner_stats(access_token="tok-user-1", role="owner")

    with pytest.raises(OwnerAccessDenied):
        client.verify_owner_access(access_token="tok-del-owner")

    verified = client.verify_owner_access(access_token="tok-owner-1")
    assert verified == {"authorized": True, "user_id": "owner-1", "role": "owner"}

    stats = client.get_owner_stats(access_token="tok-owner-1")["stats"]
    assert stats["total_users"] == 2
    assert set(stats.keys()) >= {
        "total_users", "online_users", "dau", "wau", "mau", "active_installations", "total_downloads"
    }
    assert "messages" not in stats and "memories" not in stats


def test_online_rbac_verifies_server_profile_via_http_adapter(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key-fixture")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-key-fixture")

    calls = []

    def fake_http(*, method, url, headers, json_body, params, timeout):
        calls.append((method, url, headers, params))
        if url.endswith("/auth/v1/user"):
            token = headers["Authorization"].split(" ", 1)[1]
            if token == "user-jwt":
                return 200, {"id": "u-normal"}
            if token == "owner-jwt":
                return 200, {"id": "u-owner"}
            return 401, {"error": "invalid"}
        if url.endswith("/rest/v1/nova_profiles"):
            assert headers["Authorization"] == "Bearer service-key-fixture"
            uid = params["id"].removeprefix("eq.")
            role = "owner" if uid == "u-owner" else "user"
            return 200, [{"id": uid, "role": role, "display_name": uid, "deleted_at": None}]
        if url.endswith("/rest/v1/rpc/get_nova_owner_stats"):
            return 200, [{"total_users": 42, "online_users": 3, "dau": 10, "wau": 20, "mau": 35}]
        return 404, {}

    client = SupabaseSyncClient(http_handler=fake_http)
    assert client.is_configured is True
    assert client.mode == "online_supabase"

    with pytest.raises(OwnerAccessDenied):
        client.verify_owner_access(access_token="user-jwt", role="owner")

    stats = client.get_owner_stats(access_token="owner-jwt")
    assert stats["stats"]["total_users"] == 42


def test_device_tracking_and_revocation(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))

    client = SupabaseSyncClient()
    reg1 = client.register_or_heartbeat_device(
        user_id="user-1", device_id="dev-a", platform_name="windows", app_version="3.1.0"
    )
    reg2 = client.register_or_heartbeat_device(
        user_id="user-1", device_id="dev-b", platform_name="windows", app_version="3.1.0"
    )
    assert reg1["allowed"] is True and reg2["allowed"] is True
    assert client.is_device_active(user_id="user-1", device_id="dev-a") is True

    rev = client.revoke_device(user_id="user-1", device_id="dev-a")
    assert rev["revoked"] is True
    assert client.is_device_active(user_id="user-1", device_id="dev-a") is False

    # Heartbeat from a revoked device must be denied
    hb = client.register_or_heartbeat_device(user_id="user-1", device_id="dev-a")
    assert hb["allowed"] is False and hb["revoked"] is True

    # Revoke all other devices keeps current device active
    client.register_or_heartbeat_device(user_id="user-1", device_id="dev-c")
    bulk = client.revoke_all_other_devices(user_id="user-1", current_device_id="dev-c")
    assert bulk["revoked_count"] == 1
    assert client.is_device_active(user_id="user-1", device_id="dev-b") is False
    assert client.is_device_active(user_id="user-1", device_id="dev-c") is True


def test_opt_in_encrypted_sync_and_safe_deletion(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    _seed_local_profile_db(tmp_path)

    client = SupabaseSyncClient()

    # Must NOT sync without explicit opt_in=True
    refused = client.sync_local_to_cloud(user_id="user-1", opt_in=False, encryption_key="test-passphrase-key")
    assert refused == {"synced": False, "reason": "opt_in_required", "mode": "offline_local"}

    # Temporary mode must also block sync
    (tmp_path / "memory_settings.json").write_text(
        json.dumps({"memory_enabled": True, "temporary_mode": True}),
        encoding="utf-8",
    )
    temp_blocked = client.sync_local_to_cloud(user_id="user-1", opt_in=True, encryption_key="test-passphrase-key")
    assert temp_blocked["synced"] is False and temp_blocked["reason"] == "temporary_mode_active"

    # Turn off temporary mode and run opt-in encrypted sync
    (tmp_path / "memory_settings.json").write_text(
        json.dumps({"memory_enabled": True, "temporary_mode": False}),
        encoding="utf-8",
    )
    synced = client.sync_local_to_cloud(user_id="user-1", opt_in=True, encryption_key="test-passphrase-key")
    assert synced["synced"] is True
    assert synced["encryption_algo"] == "AES-256-GCM"
    assert synced["synced_memories"] == 1
    assert synced["synced_conversations"] == 1
    assert synced["synced_messages"] == 2

    raw_state = json.loads((tmp_path / ".cloud_sync_state.json").read_text(encoding="utf-8"))
    serialized = json.dumps(raw_state)
    assert "navy blue" not in serialized
    assert "Remember my coffee preference" not in serialized

    # Verify ciphertext actually decrypts cleanly with profile salt + passphrase
    salt = (tmp_path / ".cloud_sync_salt").read_bytes()
    mem_row = raw_state["memories"]["user-1:favorite_color"]
    decrypted_mem = decrypt_sync_payload(
        {
            "encrypted_payload": mem_row["encrypted_value"],
            "encryption_iv": mem_row["encryption_iv"],
            "encryption_tag": mem_row["encryption_tag"],
        },
        "test-passphrase-key",
        salt=salt,
    )
    assert decrypted_mem == {"value": "navy blue"}

    # Standalone encrypt/decrypt round-trip
    env = encrypt_sync_payload({"hello": "world"}, "another-key")
    assert decrypt_sync_payload(env, "another-key") == {"hello": "world"}

    # Safe account deletion requires confirm=True
    assert client.delete_account(user_id="user-1", confirm=False)["deleted"] is False
    deleted = client.delete_account(user_id="user-1", confirm=True, delete_local=True)
    assert deleted["deleted"] is True and deleted["local_cleared"] is True
    assert not (tmp_path / "nova_memory.db").exists()


def test_mongo_analytics_bridge_degrades_gracefully(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    bridge = MongoAnalyticsBridge()
    assert bridge.enabled is False
    assert bridge.record_event("app_open")["mode"] == "disabled"
    assert bridge.get_summary() == {"enabled": False, "connected": False, "total_events": 0}

    # Even with MONGODB_URI set and pymongo missing/failing, degrades cleanly without raising
    monkeypatch.setitem(sys.modules, "pymongo", None)
    bridge_with_uri = MongoAnalyticsBridge(uri="mongodb://127.0.0.1:27017/nova")
    assert bridge_with_uri.enabled is True
    res = bridge_with_uri.record_event(
        "app_open",
        metadata={"app_version": "3.1.0", "password": "never-store", "message": "secret"},
    )
    assert res["recorded"] is False and res["mode"] == "degraded"
    assert bridge_with_uri.get_summary()["connected"] is False


def test_online_sync_devices_and_account_deletion_via_http_adapter(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key-fixture")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-key-fixture")
    _seed_local_profile_db(tmp_path)

    requests_seen = []

    def fake_http(*, method, url, headers, json_body, params, timeout):
        requests_seen.append((method, url, json_body, params))
        if url.endswith("/rest/v1/nova_devices") and method == "GET":
            return 200, []
        if url.endswith("/rest/v1/nova_devices") and method == "POST":
            return 201, [json_body]
        if url.endswith("/rest/v1/nova_devices") and method == "PATCH":
            return 200, [{"device_id": "dev-online", "revoked_at": json_body["revoked_at"]}]
        if url.endswith("/rest/v1/nova_user_memories") and method == "POST":
            return 201, json_body
        if url.endswith("/rest/v1/nova_conversations") and method == "POST":
            return 201, [{"id": "conv-uuid-1", **json_body}]
        if url.endswith("/rest/v1/nova_messages") and method == "POST":
            return 201, json_body
        if method in ("DELETE", "PATCH"):
            return 200, []
        return 404, {}

    client = SupabaseSyncClient(http_handler=fake_http)
    dev = client.register_or_heartbeat_device(user_id="u1", device_id="dev-online", access_token="jwt-1")
    assert dev["allowed"] is True

    sync_res = client.sync_local_to_cloud(
        user_id="u1",
        opt_in=True,
        encryption_key="online-passphrase",
        access_token="jwt-1",
    )
    assert sync_res["synced"] is True
    assert sync_res["mode"] == "online_supabase"
    assert sync_res["synced_memories"] == 1
    assert sync_res["synced_messages"] == 2

    # Ensure no plaintext secrets/messages were ever posted
    posted_bodies = json.dumps([body for _, _, body, _ in requests_seen if body is not None])
    assert "navy blue" not in posted_bodies
    assert "Remember my coffee preference" not in posted_bodies

    rev = client.revoke_device(user_id="u1", device_id="dev-online", access_token="jwt-1")
    assert rev["revoked"] is True

    deleted = client.delete_account(user_id="u1", confirm=True, access_token="jwt-1", delete_local=True)
    assert deleted["deleted"] is True and deleted["local_cleared"] is True
    assert any(method == "DELETE" and url.endswith("/auth/v1/admin/users/u1") for method, url, _, _ in requests_seen)


def test_supabase_migration_sql_enforces_rls_and_owner_safety():
    schema_path = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "001_nova_global_schema.sql"
    sql = schema_path.read_text(encoding="utf-8")
    for table in (
        "nova_profiles",
        "nova_devices",
        "nova_conversations",
        "nova_messages",
        "nova_user_memories",
        "nova_app_releases",
        "nova_telemetry_events",
        "nova_feedback",
    ):
        assert f"public.{table}" in sql
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in sql

    assert "prevent_nova_role_escalation" in sql
    assert "nova_telemetry_user_insert" in sql
    assert "nova_feedback_user_insert" in sql
    assert "nova_app_releases_owner_only" in sql
    assert "get_nova_owner_stats" in sql
    assert "nova_owner_stats_view" in sql

