import json
import pytest
from src.agent import run_agent

QUESTION = "Кто преподаёт курс «Машинное обучение»?"

def scripted(name, args):
    def reply(messages, tools):
        if len(messages) == 2:
            function = {"name": name, "arguments": json.dumps(args)}
            message = {"tool_calls": [{"type": "function", "id": "demo", "function": function}]}
        else:
            assert messages[2]["tool_calls"][0]["function"]["name"] == "search_documents"
            found = json.loads(messages[3]["content"])
            assert found["section"] == "Машинное обучение"
            assert "Екатерина Лисина" in found["text"]
            message = {"content": "Екатерина Лисина"}
        return {"choices": [{"message": message}], "usage": {"total_tokens": 12}}
    return reply

@pytest.mark.parametrize("name", ["function=search_documents", "function = search_documents"])
def test_prefixed_search(name):
    r = run_agent(QUESTION, llm=scripted(name, {"query": QUESTION}))
    assert r["action"] == "search_documents"
    assert r["trace"][0]["original_tool_name"] == name

@pytest.mark.parametrize("name", ["function=refund_order", "function=other", "function=function=search_documents"])
def test_no_other_alias(name):
    assert run_agent(QUESTION, llm=scripted(name, {}))["action"] == "unknown_tool"

@pytest.mark.parametrize("name", ["function=search_documents", "function = search_documents"])
def test_extra_parameter(name):
    reply = scripted(name, {"query": QUESTION, "confirmation": True})
    assert run_agent(QUESTION, llm=reply)["action"] == "invalid_arguments"
