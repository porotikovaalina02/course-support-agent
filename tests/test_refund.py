import shutil
import pytest
from contextlib import closing
from src.database import get_connection, DB_PATH
from src.tools import refund_order

@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "shop.db"
    shutil.copy2(DB_PATH, db_path)
    return db_path

def test_refund_success(test_db):
    result = refund_order("A-102", "boris.kovalev@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "refund"
    assert result["amount"] == 8900
    with closing(get_connection(test_db)) as conn:
        status = conn.execute("SELECT status FROM orders WHERE id = ?", ("A-102",)).fetchone()[0]
        amount = conn.execute("SELECT amount FROM refunds WHERE order_id = ?", ("A-102",)).fetchone()[0]
    assert status == "refunded"
    assert amount == 8900

def test_refund_cancelled(test_db):
    result = refund_order("A-102", "boris.kovalev@example.com", confirmation = False, db_path = test_db)
    assert result["action"] == "cancel_action"
    with closing(get_connection(test_db)) as conn:
        status = conn.execute("SELECT status FROM orders WHERE id = ?", ("A-102",)).fetchone()[0]
        count = conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id = ?", ("A-102",)).fetchone()[0]
    assert status == "paid"
    assert count == 0

def test_refund_without_confirmation(test_db):
    result = refund_order("A-102", "boris.kovalev@example.com", db_path = test_db)
    assert result["action"] == "await_confirmation"
    with closing(get_connection(test_db)) as conn:
        status = conn.execute("SELECT status FROM orders WHERE id = ?", ("A-102",)).fetchone()[0]
        count = conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id = ?", ("A-102",)).fetchone()[0]
    assert status == "paid"
    assert count == 0

def test_double_refund(test_db):
    refund_order("A-102", "boris.kovalev@example.com", confirmation = True, db_path = test_db)
    result = refund_order("A-102", "boris.kovalev@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "deny_refund"
    assert result["reason"] == "already_refunded"
    with closing(get_connection(test_db)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id = ?", ("A-102",)).fetchone()[0]
    assert count == 1