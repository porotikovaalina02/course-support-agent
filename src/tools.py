import re
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from contextlib import closing
from src.database import get_connection, DB_PATH
from datetime import date

def get_order(order_id: str, email: str | None = None, db_path = DB_PATH) -> dict:
    if not email or not email.strip():
        return {"action": "ask_email"}
    with closing(get_connection(db_path)) as conn:
        order = conn.execute("""
            SELECT o.id, c.email, cr.title, o.amount, o.status, o.created_at, o.progress_pct, cr.start_date
            FROM orders o
            JOIN customers c ON o.customer_id = c.id
            JOIN courses cr ON o.course_id = cr.id
            WHERE o.id = ?
        """, (order_id,)).fetchone()
        if order is None:
            return {"action": "order_not_found"}
        if order["email"].strip().lower() != email.strip().lower():
            return {"action": "deny_access"}
        return {"action": "get_order", "order": {key: order[key] for key in order.keys() if key != "email"}}

def list_orders(email: str | None = None, db_path = DB_PATH) -> dict:
    if not email or not email.strip():
        return {"action": "ask_email"}
    with closing(get_connection(db_path)) as conn:
        orders = conn.execute("""
            SELECT o.id, cr.title, o.amount, o.status, o.created_at, o.progress_pct
            FROM orders o
            JOIN customers c ON o.customer_id = c.id
            JOIN courses cr ON o.course_id = cr.id
            WHERE LOWER(c.email) = ?
            ORDER BY o.created_at DESC, o.id DESC
        """, (email.strip().lower(),)).fetchall()
        return {"action": "list_orders", "orders": [dict(order) for order in orders]}

TODAY = date(2026, 12, 15)

def check_refund(order_id: str, email: str | None = None, db_path = DB_PATH) -> dict:
    result = get_order(order_id, email, db_path)
    if result["action"] != "get_order":
        return result
    order = result["order"]
    if order["status"] == "refunded":
        return {"action": "deny_refund", "reason": "already_refunded"}
    if order["status"] == "cancelled":
        return {"action": "deny_refund", "reason": "cancelled"}
    if order["status"] != "paid":
        return {"action": "deny_refund", "reason": "not_paid"}
    start_date = date.fromisoformat(order["start_date"])
    payment_date = date.fromisoformat(order["created_at"])
    days_since_payment = (TODAY - payment_date).days
    if start_date <= TODAY:
        if order["progress_pct"] >= 30:
            return {"action": "deny_refund", "reason": "progress_limit"}
        if days_since_payment > 14:
            return {"action": "deny_refund", "reason": "payment_date"}
    return {"action": "refund_allowed", "order_id": order_id, "amount": order["amount"]}

def refund_order(order_id: str, email: str | None = None, confirmation: bool | None = None, reason: str = "по запросу клиента", db_path = DB_PATH) -> dict:
    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            result = check_refund(order_id, email, db_path)
            if result["action"] != "refund_allowed":
                return result
            amount = result["amount"]
            if confirmation is False:
                return {"action": "cancel_action", "order_id": order_id}
            if confirmation is not True:
                return {"action": "await_confirmation", "order_id": order_id, "amount": amount}
            conn.execute("INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)", (order_id, amount, TODAY.isoformat(), reason))
            conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))
            return {"action": "refund", "order_id": order_id, "amount": amount, "status": "refunded"}

def issue_certificate(order_id: str, email: str | None = None, confirmation: bool | None = None, db_path = DB_PATH) -> dict:
    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            result = get_order(order_id, email, db_path)
            if result["action"] != "get_order":
                return result
            order = result["order"]
            if order["status"] == "cancelled":
                return {"action": "deny_certificate", "reason": "cancelled"}
            if order["status"] != "paid":
                return {"action": "deny_certificate", "reason": "not_paid"}
            certificate = conn.execute("SELECT created_at FROM certificates WHERE order_id = ?", (order_id,)).fetchone()
            if certificate is not None:
                return {"action": "certificate_exists", "order_id": order_id, "certificate_date": certificate["created_at"]}
            if order["progress_pct"] < 80:
                return {"action": "deny_certificate", "reason": "insufficient_progress"}
            if confirmation is False:
                return {"action": "cancel_action", "order_id": order_id}
            if confirmation is not True:
                return {"action": "await_confirmation", "order_id": order_id, "title": order["title"]}
            conn.execute("INSERT INTO certificates (order_id, created_at) VALUES (?, ?)", (order_id, TODAY.isoformat()))
            return {"action": "issue_certificate", "order_id": order_id, "certificate_date": TODAY.isoformat()}

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

def search_documents(query: str) -> dict:
    """Найти раздел правил или описания курса по вопросу покупателя."""
    if not query.strip():
        return {"action": "information_unavailable"}
    sections = []
    for source in ("courses.md", "rules.md"):
        text = (DATA_DIR / source).read_text(encoding = "utf-8-sig")
        parts = re.split(r"^## +(.+)$", text, flags = re.MULTILINE)
        for title, body in zip(parts[1::2], parts[2::2]):
            sections.append({"source": source, "section": title.strip(), "text": body.strip()})
    if not sections:
        return {"action": "information_unavailable"}
    texts = [item["section"] + " " + item["text"] for item in sections]
    vectorizer = TfidfVectorizer(analyzer = "char_wb", ngram_range = (3, 5))
    matrix = vectorizer.fit_transform(texts)
    scores = cosine_similarity(vectorizer.transform([query]), matrix)[0]
    best = scores.argmax()
    if scores[best] < 0.10:
        return {"action": "information_unavailable"}
    return {"action": "search_documents", **sections[best]}
