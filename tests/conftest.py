import json
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from servicepilot.agent import Agent
from servicepilot.app import create_app
from servicepilot.llm import OpenAICompatLLM
from servicepilot.state import Store

START = datetime.fromisoformat("2026-12-01T09:30:00+05:30")


@pytest.fixture
def store():
    return Store(path=None, start=START)


@pytest.fixture
def agent(store):
    return Agent(store)


@pytest.fixture
def client(tmp_path):
    st = Store(path=tmp_path / "state.json", start=START)
    app = create_app(store=st, llm=__import__("servicepilot.llm", fromlist=["RuleEngine"]).RuleEngine(), webhook=None)
    with TestClient(app) as c:
        c.store = st
        yield c


def fake_llm(responder, retries=1):
    """An OpenAI-compatible LLM backed by httpx.MockTransport. responder(system, user) -> str|httpx.Response."""
    calls = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        calls.append((system, user))
        out = responder(system, user)
        if isinstance(out, httpx.Response):
            return out
        return httpx.Response(200, json={"choices": [{"message": {"content": out}}], "usage": {"total_tokens": 42}})

    llm = OpenAICompatLLM(name="mock", base_url="http://llm.test/v1", model="mock-1", api_key="test", retries=retries,
                          transport=httpx.MockTransport(handler))
    llm.calls = calls
    return llm
