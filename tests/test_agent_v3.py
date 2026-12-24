import json
import shutil
import sqlite3
from contextlib import closing
import pytest
from src.agent import run_agent
from src.database import DB_PATH

def model(second = "issue_certificate", **extra):
    def respond(messages, tools):
        calls = []
        for i, name in enumerate(["get_order", second]):
            args = {"order_id": "A-105"}
            if i == 1:
                args.update(extra)
            calls.append({"id": str(i), "type": "function",
                          "function": {"name": name, "arguments": json.dumps(args)}})
        return {"choices": [{"message": {"tool_calls": calls}}], "usage": {"total_tokens": 50}}
    return respond

@pytest.fixture
def db(tmp_path):
    return shutil.copy2(DB_PATH, tmp_path / "shop.db")

@pytest.mark.parametrize("decision, action", [(True, "issue_certificate"), (False, "cancel_action"),
                                              (None, "await_confirmation")])
def test_read_then_certificate(db, decision, action):
    def count():
        with closing(sqlite3.connect(db)) as conn:
            return conn.execute("SELECT count(*) FROM certificates WHERE order_id='A-105'").fetchone()[0]

    def confirm(question):
        assert "A-105" in question and count() == 0
        return decision

    r = run_agent("Выдайте сертификат A-105 anna.belova@example.com", db_path = db, llm = model(), confirm = confirm)
    assert r["action"] == action and r["confirmation_requested"]
    assert count() == int(decision is True)

@pytest.mark.parametrize("llm", [model(order_id = "A-106"), model(confirmation = True), model("refund_order")])
def test_reject_other_pairs(db, llm):
    before = db.read_bytes()
    r = run_agent("Сертификат A-105 anna.belova@example.com", db_path = db, llm = llm, confirm = lambda q: True)
    assert r["action"] == "ask_order" and not r["confirmation_requested"]
    assert before == db.read_bytes()

def test_pair_foreign_order(db):
    before = db.read_bytes()
    r = run_agent("Сертификат A-105 boris.kovalev@example.com", db_path = db, llm = model(), confirm = lambda q: True)
    assert r["action"] == "deny_access" and not r["confirmation_requested"]
    assert before == db.read_bytes()
