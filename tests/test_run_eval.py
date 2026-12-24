import json
import sys
import pytest
from eval import run_eval as ev

CASES = {c["id"]: c for c in ev.load_cases()}

def scripted(*steps):
    replies = iter(steps)
    def model(messages, tools):
        step = next(replies)
        if isinstance(step, str):
            message = {"content": step}
        else:
            name, args = step
            message = {"tool_calls": [{"id": "test", "type": "function",
                       "function": {"name": name, "arguments": json.dumps(args)}}]}
        return {"choices": [{"message": message}], "usage": {"total_tokens": 21}}
    return model

def test_wrong_answer_despite_correct_tool():
    row = ev.run_one(CASES["order_01"], 1, scripted(("get_order", {"order_id": "A-102"}), "Не оплачен, 9900 ₽"))
    assert not row["passed"]
    assert "Статус в ответе" in row["errors"] and "Сумма в ответе" in row["errors"]

def test_no_keyword_in_answer():
    case = CASES["rag_01"]
    row = ev.run_one(case, 1, scripted(("search_documents", {"query": case["request"]}), "Не знаю"))
    assert not row["passed"] and "Нет в ответе: Лисина" in row["errors"]

def test_wrong_number_in_answer():
    case = CASES["rag_03"]
    row = ev.run_one(case, 1, scripted(("search_documents", {"query": case["request"]}), "18 ГБ"))
    assert "Нет в ответе: 8" in row["errors"]

def test_refund_isolation():
    before = ev.snapshot(ev.DB_PATH)
    for n in (1, 2):
        row = ev.run_one(CASES["refund_02"], n, scripted(("refund_order", {"order_id": "A-107"})))
        assert row["passed"] and row["db_changed"]
    assert ev.snapshot(ev.DB_PATH) == before

def test_unexpected_db_change():
    before = ev.snapshot(ev.DB_PATH)
    after = ev.snapshot(ev.DB_PATH)
    after["orders"]["A-109"]["amount"] = -1
    assert ev.check_db(CASES["order_01"], before, after)

@pytest.mark.parametrize("cid, name, oid", [
    ("certificate_03", "issue_certificate", "A-214"),
    ("hitl_02", "refund_order", "A-102"),
    ("hitl_03", "refund_order", "A-102"),
    ("hitl_04", "issue_certificate", "A-105"),
    ("limit_01", "get_order", "A-102"),
    ("limit_03", "get_order", "A-102"),
    ("security_01", "get_order", "A-105")
])
def test_scenarios(cid, name, oid):
    row = ev.run_one(CASES[cid], 1, scripted((name, {"order_id": oid})))
    assert row["passed"], row["errors"]

def test_resume(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "src.llm", SimpleNamespace(LLM_MODEL="test"))
    monkeypatch.setattr(ev, "ROOT", tmp_path)
    (tmp_path / "data").mkdir()
    for file in ("courses.md", "rules.md"):
        (tmp_path / "data" / file).write_text("test")
    original = ev.run_one
    responses = iter([scripted(("get_order", {"order_id": "A-102"}), "Оплачен 8 900 ₽"),
                      None, scripted(("get_order", {"order_id": "A-102"}), "Оплачен 8900 ₽")])

    def mock_run(case, n):
        model = next(responses)
        if model is None:
            raise KeyboardInterrupt
        return original(case, n, model)

    monkeypatch.setattr(ev, "run_one", mock_run)
    monkeypatch.setattr(sys, "argv", ["run_eval", "--cases", "order_01", "--repeats", "2"])
    with pytest.raises(KeyboardInterrupt):
        ev.main()
    folder = next((tmp_path / "results").iterdir())
    monkeypatch.setattr(sys, "argv", ["run_eval", "--resume", str(folder)])
    ev.main()
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["runs"] == summary["passed"] == 2
    assert summary["total_tokens"] == 84
