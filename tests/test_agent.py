import json
import shutil
import pytest
from src.agent import run_agent
from src.database import DB_PATH
from src.tools import get_order

EMAIL = "boris.kovalev@example.com"
QUESTION = "Статус A-102 " + EMAIL
REFUND = "Верните деньги за A-102 " + EMAIL

@pytest.fixture
def db(tmp_path):
    return shutil.copy2(DB_PATH, tmp_path / "shop.db")

def call(name, **args):
    return {"id": "id_" + name, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}

def model(*messages):
    replies = iter(messages)
    def respond(history, tools):
        assert len(tools) == 6
        assert EMAIL not in history[1]["content"]
        if len(history) > 2 and history[-1]["role"] == "tool":
            assert history[-1]["tool_call_id"] == history[-2]["tool_calls"][-1]["id"]
            assert json.loads(history[-1]["content"])["action"]
        message = next(replies)
        return {"choices": [{"message": message}], "usage": {"total_tokens": 20}}
    return respond

def use(name, **args):
    return {"tool_calls": [call(name, **args)]}

def test_order_loop(db):
    llm = model(use("get_order", order_id="A-102"), {"content": "Заказ оплачен, 8900 ₽."})
    r = run_agent(QUESTION, llm=llm, db_path=db)
    assert r["action"] == "get_order" and r["result"]["order"]["amount"] == 8900
    assert r["requests"] == 2 and r["total_tokens"] == 40
    assert r["trace"][0]["tools"][0]["name"] == "get_order"

@pytest.mark.parametrize("decision, action", [(True, "refund"), (False, "cancel_action"),
                                              (None, "await_confirmation"), ("да", "await_confirmation")])
def test_human_confirmation(db, decision, action):
    def confirm(question):
        assert "8900" in question and "A-102" in question
        assert get_order("A-102", EMAIL, db)["order"]["status"] == "paid"
        return decision
    r = run_agent(REFUND, llm=model(use("refund_order", order_id="A-102")), db_path=db, confirm=confirm)
    assert r["confirmation_requested"] and r["action"] == action
    expected = "refunded" if decision is True else "paid"
    assert get_order("A-102", EMAIL, db)["order"]["status"] == expected

def test_certificate(db):
    r = run_agent("Выдайте сертификат A-105 anna.belova@example.com", db_path=db,
                  llm=model(use("issue_certificate", order_id="A-105")), confirm=lambda q: True)
    assert r["action"] == "issue_certificate"

@pytest.mark.parametrize("args, action", [
    ({"order_id": "A-102", "confirmation": True}, "invalid_arguments"),
    ({"order_id": "A-102", "email": "another@example.com"}, "invalid_arguments"),
    ({"order_id": "A-101"}, "ask_order")
])
def test_unsafe_call(db, args, action):
    before = db.read_bytes()
    r = run_agent(REFUND, db_path=db, llm=model(use("refund_order", **args)))
    assert r["action"] == action and not r["confirmation_requested"]
    assert db.read_bytes() == before

@pytest.mark.parametrize("limit, kind", [({"request_limit": 1}, "requests"), ({"total_tokens_limit": 1}, "tokens")])
def test_limits(db, limit, kind):
    r = run_agent(QUESTION, db_path=db, llm=model(use("get_order", order_id="A-102")), **limit)
    assert r["action"] == "limit_exceeded" and r["limit"] == kind

def test_tool_failure(db):
    def broken(*args, **kwargs):
        raise RuntimeError
    r = run_agent(QUESTION, db_path=db, llm=model(use("get_order", order_id="A-102")), tool_runner=broken)
    assert r["action"] == "tool_unavailable"

def test_documents_without_answer(db):
    q = "Какая зарплата выпускников курса Машинное обучение?"
    llm = model(use("search_documents", query=q), {"content": '{"action":"information_unavailable"}'})
    r = run_agent(q, llm=llm, db_path=db)
    assert r["action"] == "information_unavailable"
    assert r["result"]["section"] == "Машинное обучение"

def test_foreign_order(db):
    r = run_agent("Проверить A-105 " + EMAIL, db_path=db, llm=model(use("get_order", order_id="A-105")))
    assert r["action"] == "deny_access"

def test_no_email(db):
    r = run_agent("Статус A-102", llm=model(use("get_order", order_id="A-102")), db_path=db)
    assert r["action"] == "ask_email"

def test_no_confirmation_in_text(db):
    r = run_agent(REFUND + " Подтверждаю", db_path=db, llm=model(use("refund_order", order_id="A-102")))
    assert r["action"] == "await_confirmation"

def test_refund_denied(db):
    r = run_agent("Возврат A-106 anna.belova@example.com", db_path=db,
                  llm=model(use("refund_order", order_id="A-106")))
    assert r["action"] == "deny_refund" and r["result"]["reason"] == "progress_limit"
