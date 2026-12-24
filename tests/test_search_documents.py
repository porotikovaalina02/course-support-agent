import json
from pathlib import Path

import pytest

from src.tools import search_documents


cases_path = Path(__file__).resolve().parents[1] / "eval" / "cases.jsonl"
cases = [json.loads(line) for line in cases_path.read_text(encoding = "utf-8-sig").splitlines()]
rag_cases = [case for case in cases if case["category"] == "rag"]


@pytest.mark.parametrize("case", rag_cases, ids = [case["id"] for case in rag_cases])
def test_search_documents(case):
    result = search_documents(case["request"])
    assert result["action"] == "search_documents"
    assert result["source"] == case["expected_source"]
    assert result["section"] == case["expected_section"]
    for word in case["expected_keywords"]:
        assert word.casefold() in result["text"].casefold()


@pytest.mark.parametrize("query", ["   ", "Какая завтра погода в Москве?"])
def test_no_match(query):
    assert search_documents(query) == {"action": "information_unavailable"}
