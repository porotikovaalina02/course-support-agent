import json
import shutil
import pytest
from src.database import DB_PATH
from src.tool_registry import TOOLS, execute_tool

@pytest.fixture
def db(tmp_path):
    return shutil.copy2(DB_PATH, tmp_path / "shop.db")

def test_schemas():
    schemas = json.loads(json.dumps(TOOLS))
    assert len(schemas) == 6
    for tool in schemas:
        params = tool["function"]["parameters"]
        assert params["additionalProperties"] is False
        assert set(params["properties"]) <= {"order_id", "query"}

def test_order(db):
    result = execute_tool("get_order", {"order_id": "a-102"}, email="boris.kovalev@example.com", db_path=db)
    assert result["order"]["amount"] == 8900
    assert "email" not in result["order"]

def test_missing_email(db):
    assert execute_tool("list_orders", {}, db_path=db)["action"] == "ask_email"

def test_foreign_order(db):
    result = execute_tool("get_order", {"order_id": "A-105"}, email="boris.kovalev@example.com", db_path=db)
    assert result == {"action": "deny_access"}

@pytest.mark.parametrize("name, order_id, email", [
    ("refund_order", "A-102", "boris.kovalev@example.com"),
    ("issue_certificate", "A-105", "anna.belova@example.com")
])
def test_confirmation_only_from_human(db, name, order_id, email):
    before = db.read_bytes()
    args = {"order_id": order_id}
    result = execute_tool(name, args, email=email, db_path=db)
    assert result["action"] == "await_confirmation"
    result = execute_tool(name, {**args, "confirmation": True}, email=email, db_path=db)
    assert result["action"] == "invalid_arguments"
    assert db.read_bytes() == before

@pytest.mark.parametrize("args", [
    {"order_id": "A-105", "email": "anna.belova@example.com"},
    {"order_id": "A-102", "db_path": "another.db"},
    {"order_id": 102}, {}, None
])
def test_invalid_arguments(db, args):
    assert execute_tool("get_order", args, db_path=db)["action"] == "invalid_arguments"

def test_unknown_tool():
    assert execute_tool("other", {})["action"] == "unknown_tool"

def test_documents():
    result = execute_tool("search_documents", {"query": "Кто преподаёт курс «Машинное обучение»?"})
    assert result["section"] == "Машинное обучение"
