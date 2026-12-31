"""Run the case assistant in the terminal, and save a log of every step."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

from .loop import CaseAssistant, Result, Step
from .skills import load_skills

SOURCE = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def cms_session(data_dir: Path) -> AsyncIterator:
    """Start the MCP server as its own process and connect to it."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    # The server gets only these settings. In particular, it never sees the OpenAI key.
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "legal_workflows.mcp_server"],
        env={"PYTHONPATH": str(SOURCE), "CMS_DATA_DIR": str(data_dir), "FASTMCP_LOG_LEVEL": "WARNING"})
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        yield session


def describe(step: Step) -> str:
    arguments = step.arguments
    if isinstance(arguments, dict):
        arguments = ", ".join(f"{k}={v}" for k, v in arguments.items())
    return f"  - {step.tool}({arguments})" + (" -> error" if step.error else "")


def save_log(path: Path, question: str, model: str, result: Result) -> None:
    """Add one line per question: every tool call, what came back, the answer and the tokens used."""
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now().isoformat(timespec="seconds"), "model": model, "question": question,
              "steps": [vars(s) for s in result.steps], "answer": result.answer, "stopped": result.stopped,
              "input_tokens": result.input_tokens, "output_tokens": result.output_tokens}
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(record, ensure_ascii=False) + "\n")


def _follow_up() -> str:
    if not sys.stdin.isatty():
        return ""
    try:
        return input("\nFollow-up (Enter to finish): ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


async def chat(question: str, data_dir: Path, out_dir: Path, today: date, model: str) -> int:
    """Answer a question, then keep going while the user types follow-ups."""
    try:
        import openai
    except ImportError:
        print('The agent needs OpenAI\'s package: pip install -e ".[agent]"', file=sys.stderr)
        return 1
    if not os.environ.get("OPENAI_API_KEY"):
        print("Set the OPENAI_API_KEY environment variable first. Never put the key in the code.", file=sys.stderr)
        return 1

    log = out_dir / "agent_log.jsonl"
    history: list = []
    async with openai.AsyncOpenAI(timeout=90) as client, cms_session(data_dir) as session:
        assistant = await CaseAssistant.connect(client, session, load_skills(), today, model=model,
                                                on_step=lambda step: print(describe(step), file=sys.stderr))
        while question:
            try:
                result = await assistant.ask(question, history)
            except openai.AuthenticationError:
                print("OpenAI did not accept the API key.", file=sys.stderr)
                return 1
            except openai.RateLimitError:
                print("OpenAI refused the request: too many requests, or no credit left.", file=sys.stderr)
                return 1
            except openai.APIStatusError as exc:
                print(f"OpenAI returned an error ({exc.status_code}): {exc.message}", file=sys.stderr)
                return 1
            except openai.APIConnectionError:
                print("Could not reach OpenAI. Check the network connection.", file=sys.stderr)
                return 1
            save_log(log, question, model, result)
            print(f"\n{result.answer}\n")
            print(f"  [{len(result.steps)} tool calls, {result.input_tokens:,} tokens in, "
                  f"{result.output_tokens:,} out; log: {log}]", file=sys.stderr)
            history = result.history
            question = _follow_up()
    return 0
