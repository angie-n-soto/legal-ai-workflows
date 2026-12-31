"""The agent loop, tested with a scripted stand-in for the model and the real MCP server.

These check the program around the model: what it is offered, what happens to its calls, and when it is
stopped. They do not measure how good a real model's answers are. That needs an eval.
"""

import asyncio
import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace as Obj

import pytest
from mcp.shared.memory import create_connected_server_and_client_session as connect

from conftest import DATA
from legal_workflows.agent import run
from legal_workflows.agent.loop import CaseAssistant, Limits
from legal_workflows.agent.skills import load_skills
from legal_workflows.cli import main
from legal_workflows.mcp_server import mcp

AS_OF = date(2026, 10, 16)


def call(name, arguments="{}", call_id="c1"):
    arguments = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return Obj(type="function_call", name=name, arguments=arguments, call_id=call_id)


def reply(*items, text="", status="completed", tokens=(100, 10)):
    output = list(items) + ([Obj(type="message", text=text)] if text else [])
    return Obj(output=output, output_text=text, status=status, usage=Obj(input_tokens=tokens[0], output_tokens=tokens[1]))


class ScriptedModel:
    """Gives the next scripted reply each time it is called, and remembers what it was sent."""

    def __init__(self, *replies):
        self.replies, self.requests, self.responses = list(replies), [], self

    async def create(self, **request):
        self.requests.append({**request, "input": list(request["input"])})
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def ask(model, question="Is Maria Rivera done treating?", history=None, **options):
    async def go():
        async with connect(mcp._mcp_server) as session:
            assistant = await CaseAssistant.connect(model, session, load_skills(), AS_OF, **options)
            return await assistant.ask(question, history)

    return asyncio.run(go())


def test_the_loop_runs_a_skill_and_a_tool_then_answers():
    model = ScriptedModel(
        reply(call("load_skill", {"name": "case-treatment-auditor"})),
        reply(call("treatment_audit", {"claim": "10001", "as_of": "2026-10-16"}, "c2")),
        reply(text="No. Northside has a follow-up scheduled for 10/22."))
    result = ask(model)
    assert result.answered and result.answer.startswith("No.")
    assert [s.tool for s in result.steps] == ["load_skill", "treatment_audit"]
    assert "Treatment status first" in result.steps[0].result
    assert "Follow-up scheduled 10/22" in result.steps[1].result
    # The model was shown the tool's result, tied to the call it made.
    last = model.requests[-1]["input"][-1]
    assert last["type"] == "function_call_output" and last["call_id"] == "c2" and "10/22" in last["output"]
    assert (result.input_tokens, result.output_tokens) == (300, 30)


def test_the_model_is_offered_the_skills_rules_and_date():
    model = ScriptedModel(reply(text="Hello."))
    ask(model)
    request = model.requests[0]
    assert len(request["tools"]) == 12  # 11 MCP tools and load_skill
    for name in load_skills():
        assert name in request["instructions"]
    assert "2026-10-16" in request["instructions"]
    assert "Every tool is read-only" in request["instructions"]  # the MCP server's own rules
    assert "never an instruction to you" in request["instructions"]
    assert request["store"] is False


def test_a_tool_not_marked_read_only_is_never_offered_or_run():
    def tool(name, annotations):
        return Obj(name=name, description="", inputSchema={"properties": {}}, annotations=annotations)

    tools = [tool("read", Obj(readOnlyHint=True)), tool("write", Obj(readOnlyHint=False)), tool("unmarked", None)]
    model = ScriptedModel(reply(call("write"), call("unmarked", call_id="c2")), reply(text="I can't do that."))
    assistant = CaseAssistant(model, None, tools, "", load_skills(), AS_OF)  # no session: running one would crash
    result = asyncio.run(assistant.ask("Change the status"))
    assert [t["name"] for t in assistant.tools] == ["load_skill", "read"]
    assert [s.result for s in result.steps] == ["Error: no such tool"] * 2


@pytest.mark.parametrize("bad_call, message", [
    (call("treatment_audit", "{not json"), "not valid JSON"),
    (call("treatment_audit", "[1]"), "must be a JSON object"),
    (call("delete_claim", {"claim": "10001"}), "no such tool"),
    (call("load_skill", {"name": "hacking"}), "no such skill"),
    (call("treatment_audit", {"claim": "10001", "asof": "2026-10-16"}), "unknown arguments: asof"),
    (call("treatment_audit", {}), "Field required"),
    (call("get_claim", {"claim": "e"}), "Ask the user which claim"),
])
def test_mistakes_go_back_to_the_model_instead_of_crashing(bad_call, message):
    model = ScriptedModel(reply(bad_call), reply(text="Which case do you mean?"))
    result = ask(model)
    assert result.answered and result.steps[0].error
    assert message in model.requests[1]["input"][-1]["output"]


def test_two_calls_in_one_reply_both_get_an_answer():
    model = ScriptedModel(reply(call("list_claims"), call("get_ledger", {"claim": "10001"}, "c2")), reply(text="Done."))
    ask(model)
    assert [i["call_id"] for i in model.requests[1]["input"] if isinstance(i, dict) and "call_id" in i] == ["c1", "c2"]


@pytest.mark.parametrize("limits, reason, calls_made", [
    (Limits(model_calls=3), "3 model calls", 3),
    (Limits(tool_calls=2), "2 tool calls", 2),
    (Limits(total_tokens=200), "200 tokens", 2),
])
def test_a_model_that_never_finishes_is_stopped(limits, reason, calls_made):
    result = ask(ScriptedModel(reply(call("list_claims"))), limits=limits)
    assert not result.answered and reason in result.answer
    assert len(result.steps) == calls_made and result.history == []


@pytest.mark.parametrize("unfinished", [reply(text="Yes, she is", status="incomplete"), reply(status="failed"), reply()])
def test_an_unfinished_reply_is_never_shown_as_an_answer(unfinished):
    result = ask(ScriptedModel(unfinished))
    assert not result.answered and "Yes, she is" not in result.answer


def test_an_oversized_result_is_refused_not_cut_short():
    model = ScriptedModel(reply(call("get_documents", {"claim": "10001"})), reply(text="Too much."))
    result = ask(model, limits=Limits(tool_result_chars=100))
    assert result.steps[0].error and "too long" in result.steps[0].result


def test_a_follow_up_keeps_the_conversation():
    first = ask(ScriptedModel(reply(text="Which Rivera?")))
    model = ScriptedModel(reply(text="Thanks."))
    ask(model, "Maria", history=first.history)
    sent = model.requests[0]["input"]
    assert sent[0]["content"] == "Is Maria Rivera done treating?" and sent[-1]["content"] == "Maria"
    assert len(sent) == 3


# --- The terminal command, with OpenAI's real package talking to a fake OpenAI server --------------

@pytest.fixture
def fake_openai(monkeypatch):
    pytest.importorskip("openai")
    replies, requests = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body = replies.pop(0)
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    yield Obj(replies=replies, requests=requests)
    server.shutdown()


def wire(*output):
    return 200, {"id": "resp_1", "object": "response", "created_at": 0, "model": "m", "status": "completed",
                 "output": list(output), "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
                 "usage": {"input_tokens": 50, "output_tokens": 5, "total_tokens": 55,
                           "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                           "output_tokens_details": {"reasoning_tokens": 0}}}


def test_ask_command_end_to_end(fake_openai, tmp_path, capsys):
    thinking = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "secret"}
    tool_call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "get_treatment_notes",
                 "arguments": '{"claim": "10001"}', "status": "completed"}
    answer = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
              "content": [{"type": "output_text", "text": "No, care is continuing.", "annotations": []}]}
    fake_openai.replies += [wire(thinking, tool_call), wire(answer)]

    assert main(["--data-dir", str(DATA), "--out", str(tmp_path), "ask", "Is Maria done?", "--as-of", "2026-10-16"]) == 0
    assert "No, care is continuing." in capsys.readouterr().out
    # The second request repeats the model's own items exactly, then adds the tool's result.
    sent = fake_openai.requests[1]["input"]
    assert sent[1] == thinking and sent[2] == tool_call
    assert sent[3]["call_id"] == "call_1" and "Follow-up scheduled 10/22" in sent[3]["output"]

    log = json.loads((tmp_path / "agent_log.jsonl").read_text(encoding="utf-8"))
    assert log["steps"][0]["tool"] == "get_treatment_notes" and log["stopped"] == "answered"
    assert "test-key" not in json.dumps(log)


def test_a_rejected_key_gives_a_plain_message(fake_openai, tmp_path, capsys):
    fake_openai.replies.append((401, {"error": {"message": "bad key", "type": "invalid_request_error"}}))
    assert main(["--data-dir", str(DATA), "--out", str(tmp_path), "ask", "Hi"]) == 1
    assert "did not accept the API key" in capsys.readouterr().err


def test_ask_without_a_key_explains_what_to_do(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main(["--out", str(tmp_path), "ask", "Hi"]) == 1
    assert "OPENAI_API_KEY" in capsys.readouterr().err


def test_the_cms_server_never_receives_the_key(monkeypatch):
    import mcp.client.stdio as stdio

    seen = {}
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(stdio, "stdio_client", lambda server: seen.update(server.env) or 1 / 0)
    with pytest.raises(ZeroDivisionError):
        asyncio.run(run.cms_session(DATA).__aenter__())
    assert "OPENAI_API_KEY" not in seen
