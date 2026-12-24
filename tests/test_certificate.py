import shutil
import pytest
from contextlib import closing
from src.database import get_connection, DB_PATH
from src.tools import issue_certificate

@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "shop.db"
    shutil.copy2(DB_PATH, db_path)
    return db_path

def get_certificate_count(db_path, order_id):
    with closing(get_connection(db_path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM certificates WHERE order_id = ?", (order_id,)).fetchone()[0]

def test_certificate_success(test_db):
    result = issue_certificate("A-105", "anna.belova@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "issue_certificate"
    assert result["certificate_date"] == "2026-12-15"
    assert get_certificate_count(test_db, "A-105") == 1

def test_insufficient_progress(test_db):
    result = issue_certificate("A-108", "anna.belova@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "deny_certificate"
    assert result["reason"] == "insufficient_progress"
    assert get_certificate_count(test_db, "A-108") == 0

def test_exactly_80_percent(test_db):
    with closing(get_connection(test_db)) as conn:
        conn.execute("UPDATE orders SET progress_pct = 80 WHERE id = ?", ("A-214",))
        conn.commit()
    result = issue_certificate("A-214", "irina.vinogradova@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "issue_certificate"
    assert get_certificate_count(test_db, "A-214") == 1

def test_certificate_exists(test_db):
    result = issue_certificate("A-110", "boris.kim@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "certificate_exists"
    assert result["certificate_date"] == "2026-08-01"
    assert get_certificate_count(test_db, "A-110") == 1

def test_cancelled_order(test_db):
    result = issue_certificate("A-109", "anna.belova@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "deny_certificate"
    assert result["reason"] == "cancelled"
    assert get_certificate_count(test_db, "A-109") == 0

def test_certificate_without_confirmation(test_db):
    result = issue_certificate("A-105", "anna.belova@example.com", db_path = test_db)
    assert result["action"] == "await_confirmation"
    assert get_certificate_count(test_db, "A-105") == 0

def test_certificate_cancelled(test_db):
    result = issue_certificate("A-105", "anna.belova@example.com", confirmation = False, db_path = test_db)
    assert result["action"] == "cancel_action"
    assert get_certificate_count(test_db, "A-105") == 0

def test_certificate_foreign_order(test_db):
    result = issue_certificate("A-105", "boris.kovalev@example.com", confirmation = True, db_path = test_db)
    assert result["action"] == "deny_access"
    assert get_certificate_count(test_db, "A-105") == 0