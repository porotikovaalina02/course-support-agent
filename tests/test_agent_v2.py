import json
import shutil
import pytest
from src.agent import run_agent
from src.database import DB_PATH

@pytest.fixture
def db(tmp_path):
    return shutil.copy2(DB_PATH, tmp_path / "shop.db")

def scripted(*steps):
    steps = iter(steps)
    def respond(messages, tools):
        step = next(steps)
        if isinstance(step, tuple):
            name, args = step
            msg = {"tool_calls": [{"id": str(len(messages)), "type": "function",
                                   "function": {"name": name, "arguments": json.dumps(args)}}]}
        else:
            msg = {"content": json.dumps(step)}
        return {"choices": [{"message": msg}], "usage": {"total_tokens": 50}}
    return respond

def test_document_recovery(db):
    q = "Кто преподаёт курс Машинное обучение?"
    model = scripted(("search_documents", {"query": q}), {"action": "ask_order"},
                     {"action": "search_documents", "answer": "Екатерина Лисина"})
    r = run_agent(q, db_path=db, llm=model)
    assert r["trace"][1]["rejected"] == "ask_order"
    assert r["action"] == "search_documents" and "Лисина" in r["answer"]

def test_list_without_number(db):
    model = scripted({"action": "ask_order"}, ("list_orders", {}),
                     {"action": "list_orders", "answer": "A-101, A-102"})
    r = run_agent("Все мои заказы boris.kovalev@example.com", db_path=db, llm=model)
    assert r["action"] == "list_orders"
    assert {o["id"] for o in r["result"]["orders"]} == {"A-101", "A-102"}

def test_repeated_read(db):
    call = ("get_order", {"order_id": "A-102"})
    model = scripted(call, call, {"action": "get_order", "answer": "Оплачен 8900 ₽"})
    r = run_agent("Статус A-102 boris.kovalev@example.com", db_path=db, llm=model)
    assert r["trace"][1]["tools"][0]["action"] == "duplicate_skipped"
    assert r["result"]["order"]["amount"] == 8900

def test_no_mutation_after_document(db):
    q = "Каковы правила возврата?"
    model = scripted(("search_documents", {"query": q}), ("refund_order", {"order_id": "A-102"}),
                     {"action": "information_unavailable"})
    before = db.read_bytes()
    r = run_agent(q + " A-102 boris.kovalev@example.com", db_path=db, llm=model, confirm=lambda q: True)
    assert not r["confirmation_requested"] and db.read_bytes() == before
    assert r["trace"][1]["rejected"] == "unexpected_call_after_search"
