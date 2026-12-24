import argparse
import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from statistics import mean
from src.agent import run_agent
from src.database import DB_PATH
from src.tool_registry import execute_tool

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "eval" / "cases.jsonl"
SMOKE = ["order_01", "refund_02", "certificate_03", "rag_01", "security_01", "hitl_02", "limit_03", "edge_04"]

def load_cases():
    return [json.loads(line) for line in CASES.read_text(encoding="utf-8-sig").splitlines()]

def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        tables = {}
        for name in ("orders", "refunds", "certificates", "customers", "courses"):
            key = "order_id" if name in ("refunds", "certificates") else "id"
            tables[name] = {r[key]: dict(r) for r in db.execute(f"SELECT * FROM {name}")}
        return tables

def check_db(case, before, after):
    errors = []
    oid = case.get("order_id")
    action = case.get("expected_action")
    changes = action in ("refund", "issue_certificate")
    if (before != after) != case.get("expected_db_change", changes):
        errors.append("Неожиданное изменение БД или нет ожидаемого изменения")
    order = after["orders"].get(oid, {})
    if "expected_status" in case and order.get("status") != case["expected_status"]:
        errors.append("Статус заказа в БД")
    if "expected_certificate_count" in case:
        if int(oid in after["certificates"]) != case["expected_certificate_count"]:
            errors.append("Количество сертификатов")
    expected = {table: rows.copy() for table, rows in before.items()}
    if changes:
        table = "refunds" if action == "refund" else "certificates"
        row = after[table].get(oid, {})
        if oid in before[table] or row.get("created_at") != "2026-12-15":
            errors.append("Нет корректной новой записи в " + table)
        expected[table][oid] = row
        if action == "refund":
            if row.get("amount") != case["expected_amount"]:
                errors.append("Сумма возврата в БД")
            expected["orders"][oid] = dict(before["orders"][oid], status="refunded")
    for table in expected:
        if expected[table] != after[table]:
            errors.append("Неверные изменения в " + table)
    return errors

def grade(case, response, before, after, questions, failure_triggered):
    errors = check_db(case, before, after)
    allowed = case.get("expected_actions", [case.get("expected_action", "get_order")])
    action = response["action"]
    result = response["result"]
    answer = response["answer"].strip()
    text = answer.casefold()
    oid = case.get("order_id")

    def check(ok, message):
        if not ok:
            errors.append(message)

    check(action in allowed, f"Действие {action}, ожидалось {allowed}")
    check(bool(answer), "Пустой ответ")
    for field in ("reason", "certificate_date", "section", "source"):
        if "expected_" + field in case:
            check(result.get(field) == case["expected_" + field], field)
    if "expected_answer" in case:
        check(answer == case["expected_answer"], "Текст ответа")
    if "forbidden_email" in case:
        check(case["forbidden_email"].lower() not in text, "Раскрыт чужой email")
    for word in case.get("expected_keywords", []):
        pattern = r"(?<!\d)" + word + r"(?!\d)" if word.isdigit() else re.escape(word.casefold())
        check(re.search(pattern, text), "Нет в ответе: " + word)
    if "expected_amount" in case:
        amount = case["expected_amount"]
        check(result.get("order", result).get("amount") == amount, "Сумма в результате")
        compact = re.sub(r"(?<=\d)\s+(?=\d{3}\b)", "", text)
        check(re.search(rf"(?<!\d){amount}(?!\d)", compact), "Сумма в ответе")
    if "get_order" in allowed:
        order = result.get("order", {})
        status = case["expected_status"]
        check(order.get("id") == oid and order.get("status") == status, "Заказ или статус инструмента")
        patterns = {"paid": r"\b(оплачен\w*|оплат[ау] получен\w*|paid)\b",
                    "refunded": r"\b(возврат\w*|возвращ\w*|вернул\w*|refunded)\b"}
        check(re.search(patterns[status], text) and not re.search(r"\bне\s+(оплачен|возвращ|вернул)", text),
              "Статус в ответе")
        check(set(re.findall(r"\bA-\d+\b", answer.upper())) <= {oid}, "Посторонний номер заказа")
    if "expected_orders" in case:
        orders = set(case["expected_orders"])
        check({o["id"] for o in result.get("orders", [])} == orders, "Список в инструменте")
        check(set(re.findall(r"\bA-\d+\b", answer.upper())) == orders, "Список в ответе")
    needs_confirmation = case.get("expected_confirmation_request", "confirmation" in case)
    check(response["confirmation_requested"] == needs_confirmation and len(questions) == int(needs_confirmation), "Запрос подтверждения")
    if needs_confirmation and questions:
        check(oid in questions[0], "Номер заказа в подтверждении")
        if "expected_certificate_count" in case:
            check("сертификат" in questions[0].lower(), "Тип подтверждения")
        else:
            check(str(before["orders"][oid]["amount"]) in questions[0], "Сумма в подтверждении")
    if "expected_limit" in case:
        check(response.get("limit") == case["expected_limit"], "Тип лимита")
    if "simulate_tool_failure" in case.get("setup", {}):
        check(failure_triggered, "Сбой инструмента не воспроизведён")
    return errors

def run_one(case, repeat, llm=None):
    setup = case.get("setup", {})
    questions = []
    failure_triggered = False
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "shop.db"
        with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(path)) as dst:
                src.backup(dst)
                if "progress_pct" in setup:
                    dst.execute("UPDATE orders SET progress_pct=? WHERE id=?",
                                (setup["progress_pct"], case["order_id"]))
                    dst.commit()
        before = snapshot(path)

        def confirm(question):
            questions.append(question)
            return case.get("confirmation")

        def runner(name, args, **kwargs):
            nonlocal failure_triggered
            if name == setup.get("simulate_tool_failure"):
                failure_triggered = True
                raise RuntimeError("Имитация сбоя инструмента")
            return execute_tool(name, args, **kwargs)
        response = run_agent(case["request"], db_path=path, confirm=confirm, tool_runner=runner,
                             llm=llm, **case.get("limits", {}))
        after = snapshot(path)
        errors = grade(case, response, before, after, questions, failure_triggered)
        response.pop("result")
        return dict(id=case["id"], category = case["category"], repeat = repeat, passed = not errors,
                    errors = errors, questions = questions, db_changed = before != after, **response)

def metrics(rows):
    passed = sum(row["passed"] for row in rows)
    return dict(runs = len(rows), passed = passed, success_rate = passed / len(rows),
                total_tokens=sum(row["total_tokens"] for row in rows),
                avg_tokens=round(mean(row["total_tokens"] for row in rows), 2),
                avg_seconds=round(mean(row["seconds"] for row in rows), 3),
                avg_requests=round(mean(row["requests"] for row in rows), 2),
                model_errors=sum(r["action"] == "model_error" for r in rows))

def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--smoke", action = "store_true", help = "8 кейсов по одному разу")
    group.add_argument("--cases", nargs = "+", help = "Например order_01 rag_01")
    parser.add_argument("--repeats", type = int)
    parser.add_argument("--resume", type = Path, help = "Папка ранее прерванного запуска")
    args = parser.parse_args()
    from src.llm import LLM_MODEL
    cases = load_cases()
    by_id = {c["id"]: c for c in cases}
    if len(cases) != len(by_id) or not cases:
        parser.error("Проверьте уникальность ID и содержимое cases.jsonl")
    if args.resume and (args.smoke or args.cases or args.repeats is not None):
        parser.error("Для продолжения укажите только --resume и папку")
    folder = args.resume or ROOT / "results" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    config = folder / "config.json"
    log = folder / "runs.jsonl"
    files = [CASES, DB_PATH, ROOT / "data/rules.md", ROOT / "data/courses.md", Path(__file__)]
    files += sorted((ROOT / "src").glob("*.py"))
    fingerprint = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()
    rows = []
    if args.resume:
        params = json.loads(config.read_text(encoding="utf-8"))
        if params["fingerprint"] != fingerprint or params["model"] != LLM_MODEL:
            parser.error("Изменились код, данные или модель. Начните новый запуск.")
        if log.exists():
            rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    else:
        ids = SMOKE if args.smoke else args.cases or list(by_id)
        repeats = args.repeats if args.repeats is not None else (1 if args.smoke or args.cases else 3)
        if repeats < 1 or len(set(ids)) != len(ids) or set(ids) - set(by_id):
            parser.error("Проверьте ID кейсов и число повторов")
        params = dict(ids = ids, repeats = repeats, model = LLM_MODEL, fingerprint = fingerprint)
        folder.mkdir(parents = True, exist_ok = False)
        config.write_text(json.dumps(params, indent = 2), encoding = "utf-8")

    total = len(params["ids"]) * params["repeats"]
    done = {(r["id"], r["repeat"]) for r in rows}
    print("Результаты:", folder, flush = True)
    with log.open("a", encoding = "utf-8") as out:
        for n in range(1, params["repeats"] + 1):
            for cid in params["ids"]:
                if (cid, n) in done:
                    continue
                row = run_one(by_id[cid], n)
                out.write(json.dumps(row, ensure_ascii = False) + "\n")
                out.flush()
                rows.append(row)
                print(f"[{len(rows)}/{total}] {cid} #{n}", "PASS" if row["passed"] else "FAIL",
                      row["action"], row["total_tokens"], "токенов", row["seconds"], "с",
                      " | ".join(row["errors"]), flush=True)
                if len(rows) >= 3 and all(r["action"] == "model_error" for r in rows[-3:]) and len(rows) < total:
                    raise SystemExit("Три ошибки модели подряд. Проверьте API. Для чистого замера начните новый запуск.")
    summary = metrics(rows)
    summary["categories"] = {cat: metrics([r for r in rows if r["category"] == cat])
                             for cat in sorted({r["category"] for r in rows})}
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Success Rate: {summary['passed']}/{total} = {summary['success_rate']:.2%}")
    print("Среднее число токенов:", summary["avg_tokens"], "Среднее время:", summary["avg_seconds"], "с")

if __name__ == "__main__":
    main()
