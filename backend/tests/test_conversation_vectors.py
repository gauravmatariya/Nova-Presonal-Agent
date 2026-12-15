import sqlite3
from modules.memory import SQLiteStore, MemoryManager
from modules.memory.conversation_vectors import recall


def test_vector_recall_restart_retention_session_and_budget(tmp_path):
    database = str(tmp_path / "memory.db")
    store = SQLiteStore(database)
    store.add("WAKE_100_old", "user", "Use terracotta for the coffee website.")
    store.add("private-session", "user", "Hidden terracotta project.")
    store.add("WAKE_200_new", "user", "Weather is cloudy.")
    query = "Kal coffee website ka color kya tha?"
    store = SQLiteStore(database)
    result = recall(store, query, "WAKE_200_new", 800)
    assert "Use terracotta" in result and "Hidden" not in result
    assert "terracotta" not in recall(store, "coffee website", "WAKE_200_new", 800)
    manager = MemoryManager(db_path=database)
    assert "Use terracotta" in manager.build_llm_context(query, "WAKE_200_new", max_char_budget=800)
    assert len(manager.build_llm_context(query, "WAKE_200_new", max_char_budget=50)) <= 50
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT count(*) FROM message_vectors").fetchone()[0] > 0
    store.clear("WAKE_100_old")
    assert "Use terracotta" not in recall(store, query, "WAKE_200_new", 800)
    with sqlite3.connect(database) as db:
        assert not db.execute("SELECT message_id FROM message_vectors WHERE message_id NOT IN (SELECT id FROM messages)").fetchall()
