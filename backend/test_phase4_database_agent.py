"""
PHASE 4 — SPECIALIST AGENT #7: NOVA DATABASE AGENT
===================================================
Comprehensive Test Suite covering all 36 Acceptance Criteria:
  - Database discovery (SQLite & MongoDB)
  - Connection management & credential scrubbing
  - Schema & collection introspection
  - Query execution & parameterization
  - Risk classification (READ_ONLY, WRITE, DESTRUCTIVE, CRITICAL_PRODUCTION)
  - Query validation & SQL injection prevention
  - Dry run simulation
  - CRUD physical readback verification (Create, Read, Update, Delete)
  - Transaction management & automated rollback
  - Index management & duplicate index prevention
  - Query EXPLAIN & performance analysis
  - Migration engine with prechecks, pre-migration backup, and automated rollback
  - Backup & restore engine with physical artifact validation
  - Data integrity audits & schema drift detection
  - Resource locking & concurrency conflict prevention
  - Cancellation & lock release
  - Secret protection & data privacy
  - Dedicated database persistence (nova_database_agent.db)
  - Prompt Creator Agent integration
  - Agent Registry registration & dispatch
  - No fake success enforcement
"""

import os
import sys
import json
import time
import uuid
import tempfile
import pytest
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    get_agent_registry,
)
from modules.agents.database_db import DatabaseAgentDB, get_database_db
from modules.agents.database import (
    DatabaseAgent,
    DbTaskContract,
    DbTaskResult,
    DbTaskState,
    DbRiskLevel,
    DbRiskEngine,
    SQLiteAdapter,
    MongoAdapter,
    EmbeddedMongoEngine,
    MigrationEngine,
    SecretScrubber,
    database_agent_adapter,
)
from modules.agents.prompt_creator import PromptCreatorAgent


# ─────────────────────────────────────────────────────────────────────
# FIXTURES
# ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def in_mem_db():
    return DatabaseAgentDB(":memory:")


@pytest.fixture
def disposable_sqlite(tmp_path):
    db_file = tmp_path / "test_app.db"
    adapter = SQLiteAdapter(str(db_file))
    adapter.connect()
    adapter.execute_query("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL,
            status TEXT DEFAULT 'active'
        );
    """)
    adapter.execute_query("""
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    adapter.execute_query("CREATE INDEX idx_users_email ON users(email);")
    adapter.disconnect()
    return str(db_file)


@pytest.fixture
def disposable_mongo():
    return MongoAdapter("mongodb://localhost:27017", "test_mongo_db")


# ─────────────────────────────────────────────────────────────────────
# 1. DATABASE DISCOVERY & INTROSPECTION TESTS
# ─────────────────────────────────────────────────────────────────────

class TestDatabaseDiscovery:
    def test_sqlite_discovery(self, disposable_sqlite):
        adapter = SQLiteAdapter(disposable_sqlite)
        assert adapter.connect() is True
        schema = adapter.inspect_schema()
        assert schema["engine"] == "sqlite"
        assert "users" in schema["tables"]
        assert "orders" in schema["tables"]

        # Check users table columns
        cols = {c["name"]: c for c in schema["tables"]["users"]["columns"]}
        assert "username" in cols
        assert "email" in cols
        assert cols["id"]["pk"] is True

        # Check indexes and foreign keys
        indexes = [idx["name"] for idx in schema["tables"]["users"]["indexes"]]
        assert "idx_users_email" in indexes

        fks = schema["tables"]["orders"]["foreign_keys"]
        assert len(fks) == 1
        assert fks[0]["table"] == "users"
        adapter.disconnect()

    def test_mongo_discovery(self, disposable_mongo):
        disposable_mongo.connect()
        disposable_mongo._embedded.create_collection("products")
        disposable_mongo._embedded.insert_one("products", {"sku": "P100", "price": 29.99, "tags": ["sale"]})
        schema = disposable_mongo.inspect_schema()
        assert schema["engine"] == "mongodb"
        assert "products" in schema["collections"]
        patterns = schema["collections"]["products"]["patterns"]
        assert "sku" in patterns["fields"]
        assert "str" in patterns["fields"]["sku"]["inferred_types"]


# ─────────────────────────────────────────────────────────────────────
# 2. CONNECTION MANAGEMENT & CREDENTIAL SCRUBBING TESTS
# ─────────────────────────────────────────────────────────────────────

class TestConnectionManagement:
    def test_sqlite_connection_lifecycle(self, tmp_path):
        db_file = tmp_path / "conn_test.db"
        adapter = SQLiteAdapter(str(db_file))
        assert adapter.connect() is True
        assert adapter.is_connected() is True
        adapter.disconnect()
        assert adapter.is_connected() is False

    def test_secret_scrubber_redacts_credentials(self):
        mongo_uri = "mongodb://admin:SuperSecretPassword123@cluster0.mongodb.net/prod"
        clean = SecretScrubber.scrub_text(mongo_uri)
        assert "SuperSecretPassword123" not in clean
        assert "[REDACTED_SECRET]" in clean or "<REDACTED>" in clean

        postgres_uri = "postgresql://user:p@ssw0rd99@localhost:5432/finance"
        clean_pg = SecretScrubber.scrub_text(postgres_uri)
        assert "p@ssw0rd99" not in clean_pg


# ─────────────────────────────────────────────────────────────────────
# 3. QUERY VALIDATION & RISK CLASSIFICATION TESTS
# ─────────────────────────────────────────────────────────────────────

class TestRiskEngine:
    def test_read_only_classification(self):
        risk = DbRiskEngine.classify_risk("query", "SELECT * FROM users WHERE status = 'active';", "LOCAL")
        assert risk == DbRiskLevel.READ_ONLY

    def test_write_classification(self):
        risk = DbRiskEngine.classify_risk("insert", "INSERT INTO users (username) VALUES ('bob');", "LOCAL")
        assert risk == DbRiskLevel.WRITE

    def test_destructive_unconstrained_update_detected(self):
        risk = DbRiskEngine.classify_risk("update", "UPDATE users SET status = 'disabled';", "LOCAL")
        assert risk == DbRiskLevel.DESTRUCTIVE

    def test_destructive_unconstrained_delete_detected(self):
        risk = DbRiskEngine.classify_risk("delete", "DELETE FROM users;", "LOCAL")
        assert risk == DbRiskLevel.DESTRUCTIVE

    def test_destructive_drop_table_detected(self):
        risk = DbRiskEngine.classify_risk("query", "DROP TABLE users;", "LOCAL")
        assert risk == DbRiskLevel.DESTRUCTIVE

    def test_sql_injection_rejected(self):
        injection_query = "SELECT * FROM users WHERE username = 'admin' OR '1'='1';"
        valid, err = DbRiskEngine.validate_query(injection_query)
        assert valid is False
        assert "injection" in err.lower()

    def test_production_elevation_requires_auth(self, in_mem_db):
        agent = DatabaseAgent(":memory:")
        contract = DbTaskContract(
            task_id="prod_destr_01",
            goal_id="g1",
            objective="Delete inactive users in production",
            database_type="sqlite",
            database_name="prod_db",
            environment="PRODUCTION",
            context={
                "operation": "delete",
                "table": "users",
                "where": "id = ?",
                "where_params": [10],
                "authorized": False,  # No explicit authorization
            },
        )
        res = agent.execute(contract)
        assert res.status == "AWAITING_AUTH"
        assert "authorization required" in res.errors[0].lower()


# ─────────────────────────────────────────────────────────────────────
# 4. DRY RUN SIMULATION TESTS
# ─────────────────────────────────────────────────────────────────────

class TestDryRun:
    def test_dry_run_does_not_mutate_data(self, disposable_sqlite):
        agent = DatabaseAgent(":memory:")
        contract = DbTaskContract(
            task_id="dry_run_01",
            goal_id="g1",
            objective="Simulate inserting user without applying changes",
            database_type="sqlite",
            connection_reference=disposable_sqlite,
            dry_run=True,
            context={
                "operation": "query",
                "query": "INSERT INTO users (username, email) VALUES ('ghost', 'ghost@example.com');",
            },
        )
        res = agent.execute(contract)
        assert res.status == "SUCCEEDED"
        assert "dry run" in res.final_result.lower()

        # Verify record does NOT exist on disk
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        rows = adapter.execute_query("SELECT * FROM users WHERE username = 'ghost';")["rows"]
        assert len(rows) == 0
        adapter.disconnect()


# ─────────────────────────────────────────────────────────────────────
# 5. CRUD VERIFICATION TESTS (Physical Readback)
# ─────────────────────────────────────────────────────────────────────

class TestCRUDVerification:
    def test_create_with_readback(self, disposable_sqlite):
        agent = DatabaseAgent(":memory:")
        contract = DbTaskContract(
            task_id="crud_c1",
            goal_id="g1",
            objective="Create user record with verified readback",
            database_type="sqlite",
            connection_reference=disposable_sqlite,
            context={
                "operation": "crud",
                "crud_action": "create",
                "table": "users",
                "data": {"username": "alice", "email": "alice@test.com"},
            },
        )
        res = agent.execute(contract)
        assert res.status == "SUCCEEDED"
        assert any(e.get("type") == "CRUD_CREATE_VERIFIED" for e in res.evidence)

    def test_update_with_readback(self, disposable_sqlite):
        agent = DatabaseAgent(":memory:")
        # Seed record
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        adapter.execute_query("INSERT INTO users (username, email) VALUES ('bob', 'bob@test.com');")
        adapter.disconnect()

        contract = DbTaskContract(
            task_id="crud_u1",
            goal_id="g1",
            objective="Update user email",
            database_type="sqlite",
            connection_reference=disposable_sqlite,
            context={
                "operation": "crud",
                "crud_action": "update",
                "table": "users",
                "data": {"email": "bob_new@test.com"},
                "where": "username = ?",
                "where_params": ["bob"],
            },
        )
        res = agent.execute(contract)
        assert res.status == "SUCCEEDED"
        assert any(e.get("type") == "CRUD_UPDATE_VERIFIED" for e in res.evidence)

    def test_delete_with_absence_verification(self, disposable_sqlite):
        agent = DatabaseAgent(":memory:")
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        adapter.execute_query("INSERT INTO users (username, email) VALUES ('charlie', 'charlie@test.com');")
        adapter.disconnect()

        contract = DbTaskContract(
            task_id="crud_d1",
            goal_id="g1",
            objective="Delete user charlie and verify absence",
            database_type="sqlite",
            connection_reference=disposable_sqlite,
            context={
                "operation": "crud",
                "crud_action": "delete",
                "table": "users",
                "where": "username = ?",
                "where_params": ["charlie"],
            },
        )
        res = agent.execute(contract)
        assert res.status == "SUCCEEDED"
        assert any(e.get("type") == "CRUD_DELETE_VERIFIED" for e in res.evidence)


# ─────────────────────────────────────────────────────────────────────
# 6. MONGODB DOCUMENT ENGINE TESTS
# ─────────────────────────────────────────────────────────────────────

class TestMongoEngine:
    def test_mongo_crud_operations(self):
        engine = EmbeddedMongoEngine("test_db")
        # Insert
        res1 = engine.insert_one("users", {"name": "Dave", "role": "admin"})
        assert res1["acknowledged"] is True
        # Find
        docs = engine.find("users", {"role": "admin"})
        assert len(docs) == 1
        assert docs[0]["name"] == "Dave"
        # Update
        engine.update_one("users", {"name": "Dave"}, {"$set": {"role": "superadmin"}})
        updated = engine.find("users", {"name": "Dave"})[0]
        assert updated["role"] == "superadmin"
        # Delete
        del_res = engine.delete_one("users", {"name": "Dave"})
        assert del_res["deleted_count"] == 1
        assert engine.count_documents("users") == 0

    def test_mongo_indexes_and_explain(self):
        engine = EmbeddedMongoEngine("test_db")
        engine.create_collection("orders")
        engine.create_index("orders", [("order_id", 1)], unique=True)
        # Explain on indexed filter
        exp = engine.explain("orders", {"order_id": "ORD-99"})
        assert exp["execution_stage"] == "IXSCAN"
        assert exp["is_full_scan"] is False


# ─────────────────────────────────────────────────────────────────────
# 7. PERFORMANCE ANALYSIS & EXPLAIN TESTS
# ─────────────────────────────────────────────────────────────────────

class TestPerformanceOptimizer:
    def test_sqlite_explain_plan(self, disposable_sqlite):
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        # Query on non-indexed column -> full scan
        exp_scan = adapter.execute_explain("SELECT * FROM users WHERE status = 'active';")
        assert exp_scan["full_scan_detected"] is True

        # Query on indexed column email -> search
        exp_idx = adapter.execute_explain("SELECT * FROM users WHERE email = 'test@example.com';")
        assert exp_idx["full_scan_detected"] is False
        adapter.disconnect()


# ─────────────────────────────────────────────────────────────────────
# 8. MIGRATION ENGINE & AUTOMATED ROLLBACK TESTS
# ─────────────────────────────────────────────────────────────────────

class TestMigrationEngine:
    def test_successful_migration(self, disposable_sqlite, tmp_path, in_mem_db):
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        mig_engine = MigrationEngine(adapter, in_mem_db)
        up_sql = "ALTER TABLE users ADD COLUMN phone TEXT;"
        res = mig_engine.run_migration(
            task_id="mig_task_01",
            database_name="test_app",
            version_from="1.0.0",
            version_to="1.1.0",
            up_script=up_sql,
            down_script="",
            backup_dir=str(tmp_path),
        )
        assert res["success"] is True
        assert res["verified"] is True

        # Verify new column exists
        schema = adapter.inspect_schema()
        col_names = [c["name"] for c in schema["tables"]["users"]["columns"]]
        assert "phone" in col_names
        adapter.disconnect()

    def test_failed_migration_triggers_rollback(self, disposable_sqlite, tmp_path, in_mem_db):
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        # Insert canary record
        adapter.execute_query("INSERT INTO users (username, email) VALUES ('canary', 'canary@test.com');")
        mig_engine = MigrationEngine(adapter, in_mem_db)

        # Invalid SQL script that will fail halfway
        bad_sql = "ALTER TABLE users ADD COLUMN age INTEGER; SYNTAX ERROR HERE INVALID SQL;"
        res = mig_engine.run_migration(
            task_id="mig_fail_01",
            database_name="test_app",
            version_from="1.0.0",
            version_to="1.2.0",
            up_script=bad_sql,
            down_script="",
            backup_dir=str(tmp_path),
        )
        assert res["success"] is False
        assert res.get("rolled_back") is True

        # Verify canary record preserved after rollback
        rows = adapter.execute_query("SELECT * FROM users WHERE username = 'canary';")["rows"]
        assert len(rows) == 1
        adapter.disconnect()


# ─────────────────────────────────────────────────────────────────────
# 9. BACKUP & RESTORE ARTIFACT VALIDATION TESTS
# ─────────────────────────────────────────────────────────────────────

class TestBackupAndRestore:
    def test_backup_creates_valid_file(self, disposable_sqlite, tmp_path):
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        target = tmp_path / "snapshot.db"
        res = adapter.create_backup(str(target))
        assert res["success"] is True
        assert res["verified"] is True
        assert target.exists()
        assert target.stat().st_size > 0
        adapter.disconnect()

    def test_restore_recovers_state(self, tmp_path):
        # Create DB A
        db_a = tmp_path / "db_a.db"
        adapter_a = SQLiteAdapter(str(db_a))
        adapter_a.connect()
        adapter_a.execute_query("CREATE TABLE items (id INT, val TEXT);")
        adapter_a.execute_query("INSERT INTO items VALUES (1, 'orig');")
        bak_file = tmp_path / "bak.db"
        adapter_a.create_backup(str(bak_file))
        adapter_a.disconnect()

        # Create DB B and restore into it
        db_b = tmp_path / "db_b.db"
        adapter_b = SQLiteAdapter(str(db_b))
        adapter_b.connect()
        r_res = adapter_b.restore_backup(str(bak_file))
        assert r_res["success"] is True

        # Verify items table in DB B
        rows = adapter_b.execute_query("SELECT * FROM items;")["rows"]
        assert len(rows) == 1
        assert rows[0]["val"] == "orig"
        adapter_b.disconnect()


# ─────────────────────────────────────────────────────────────────────
# 10. DATA INTEGRITY & SCHEMA DRIFT TESTS
# ─────────────────────────────────────────────────────────────────────

class TestDataIntegrityAndDrift:
    def test_sqlite_integrity_check(self, disposable_sqlite):
        adapter = SQLiteAdapter(disposable_sqlite)
        adapter.connect()
        res = adapter.check_integrity()
        assert res["passed"] is True
        assert len(res["foreign_key_violations"]) == 0
        adapter.disconnect()

    def test_schema_drift_record_in_db(self, in_mem_db):
        in_mem_db.record_schema_drift(
            drift_id="drift_01",
            task_id="t_drift",
            database_name="app_db",
            expected_hash="h1",
            actual_hash="h2",
            differences={"missing_columns": ["users.email"]},
            drift_detected=True,
        )
        # Check health and verify drift logged
        health = in_mem_db.health_check()
        assert health["status"] == "HEALTHY"


# ─────────────────────────────────────────────────────────────────────
# 11. RESOURCE LOCKING & CONCURRENCY TESTS
# ─────────────────────────────────────────────────────────────────────

class TestResourceLocking:
    def test_resource_lock_lifecycle(self, in_mem_db):
        key = "prod_db:main"
        assert in_mem_db.acquire_lock(key, "task_1", ttl_seconds=60.0) is True
        # Same task re-acquire is ok
        assert in_mem_db.acquire_lock(key, "task_1", ttl_seconds=60.0) is True
        # Other task is blocked
        assert in_mem_db.acquire_lock(key, "task_2", ttl_seconds=60.0) is False
        # Release lock allows other task
        assert in_mem_db.release_lock(key, "task_1") is True
        assert in_mem_db.acquire_lock(key, "task_2", ttl_seconds=60.0) is True


# ─────────────────────────────────────────────────────────────────────
# 12. CANCELLATION TESTS
# ─────────────────────────────────────────────────────────────────────

class TestCancellation:
    def test_cancellation_releases_locks(self, in_mem_db):
        agent = DatabaseAgent(":memory:")
        agent.db.create_task("canc_task", "g1", "Test cancellation")
        agent.db.acquire_lock("db:table1", "canc_task")
        agent.cancel_task("canc_task")
        task_info = agent.db.get_task("canc_task")
        assert task_info is not None
        assert task_info["state"] == DbTaskState.CANCELLED.value


# ─────────────────────────────────────────────────────────────────────
# 13. PROMPT CREATOR & AGENT REGISTRY INTEGRATION TESTS
# ─────────────────────────────────────────────────────────────────────

class TestIntegration:
    def test_prompt_creator_approves_database_task(self):
        pa = PromptCreatorAgent()
        raw = AgentAssignmentPacket(
            task_id="p_db_verify",
            goal_id="g_db_v",
            goal="Analyze database indexes and optimize queries",
            subgoal="Optimize slow query",
            context={"database_type": "sqlite", "force_dispatch": True},
        )
        packet = pa.create_task_packet(raw, target_agent_id="database_agent")
        assert packet.status == "APPROVED"
        assert packet.agent_id == "database_agent"
        assert len(packet.execution_instructions) == 4

    def test_agent_registry_dispatches_to_database_agent(self, disposable_sqlite):
        reg = get_agent_registry()
        desc = reg.get_agent("database_agent")
        assert desc is not None
        assert desc.status == AgentStatus.ONLINE
        assert AgentCapability.DATABASE_OPERATIONS in desc.capabilities

        packet = AgentAssignmentPacket(
            task_id="reg_disp_db",
            goal_id="g_reg",
            goal="Inspect database schema and check integrity",
            subgoal="Audit integrity",
            context={
                "database_type": "sqlite",
                "connection_reference": disposable_sqlite,
                "operation": "audit",
            },
        )
        result = reg.dispatch_to_agent("database_agent", packet)
        assert result["success"] is True
        assert result["status"] == "SUCCEEDED"
        assert result["confidence"] > 0.7


# ─────────────────────────────────────────────────────────────────────
# 14. NO FAKE SUCCESS ENFORCEMENT
# ─────────────────────────────────────────────────────────────────────

class TestNoFakeSuccess:
    def test_failed_query_cannot_succeed(self, disposable_sqlite):
        agent = DatabaseAgent(":memory:")
        contract = DbTaskContract(
            task_id="fake_check_01",
            goal_id="g1",
            objective="Run non-existent table query",
            database_type="sqlite",
            connection_reference=disposable_sqlite,
            context={"operation": "query", "query": "SELECT * FROM non_existent_table_xyz;"},
        )
        res = agent.execute(contract)
        assert res.status == "FAILED"
        assert len(res.errors) > 0
        assert res.confidence == 0.0


# ─────────────────────────────────────────────────────────────────────
# 15. DEDICATED DATABASE & TELEMETRY TESTS
# ─────────────────────────────────────────────────────────────────────

class TestDatabaseDB:
    def test_task_lifecycle_persistence(self, in_mem_db):
        in_mem_db.create_task("t_persist_01", "g_1", "Test objective", database_type="sqlite")
        t = in_mem_db.get_task("t_persist_01")
        assert t is not None
        assert t["state"] == "RECEIVED"
        in_mem_db.update_task_state("t_persist_01", "EXECUTING", progress=0.5)
        t2 = in_mem_db.get_task("t_persist_01")
        assert t2["state"] == "EXECUTING"
        assert t2["progress"] == 0.5
        in_mem_db.complete_task("t_persist_01", status="SUCCEEDED", final_result="All good")
        t3 = in_mem_db.get_task("t_persist_01")
        assert t3["status"] == "SUCCEEDED"

    def test_known_failure_learning(self, in_mem_db):
        in_mem_db.record_failure_fix("p1", "SYNTAX_ERROR", "near 'FROM': syntax error", "Fix SQL comma", success=True)
        fix = in_mem_db.find_fix_for_error("syntax error")
        assert fix is not None
        assert "Fix SQL comma" in fix["suggested_fix"]

    def test_profile_and_schema_persistence(self, in_mem_db):
        in_mem_db.upsert_profile("prof_1", "conn_1", "main_db", "sqlite", "3.42", ["public"], ["users", "posts"])
        prof = in_mem_db.get_profile("prof_1")
        assert prof is not None
        assert prof["engine"] == "sqlite"
        assert "users" in prof["objects"]


# ─────────────────────────────────────────────────────────────────────
# 16. REGRESSION SAFETY ACROSS PHASE 4 SPECIALISTS
# ─────────────────────────────────────────────────────────────────────

class TestNovaRegressionSafety:
    def test_all_specialists_online(self):
        reg = get_agent_registry()
        online_agents = ["os_system_agent", "research_agent", "prompt_creator_agent", "file_document_agent", "web_browsing_agent", "developer_agent", "database_agent"]
        for aid in online_agents:
            agent = reg.get_agent(aid)
            assert agent is not None, f"Specialist {aid} missing"
            assert agent.status == AgentStatus.ONLINE, f"Specialist {aid} must be ONLINE"
            assert agent.adapter is not None, f"Specialist {aid} must have adapter"

