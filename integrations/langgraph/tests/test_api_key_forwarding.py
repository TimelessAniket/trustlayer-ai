"""Tests verifying LangGraph integration forwards SDK X-API-Key unchanged."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import closing
from datetime import UTC, datetime

import httpx
from langgraph.graph import END, START, StateGraph
from trustlayer import AsyncHTTPTransport, AsyncTrustLayer, HTTPTransport, TrustLayer
from typing_extensions import TypedDict

from trustlayer_langgraph import instrument_graph

PROJECT_ID = str(uuid.uuid4())
AGENT_ID = str(uuid.uuid4())
FAKE_API_KEY = "tl_test_a1b2c3d4e5f6_langgraphFakeSecret0123456789abcdef"


class _State(TypedDict):
    value: int


def _build_graph():
    def step(state: _State) -> dict:
        return {"value": state["value"] + 1}

    builder = StateGraph(_State)
    builder.add_node("step", step)
    builder.add_edge(START, "step")
    builder.add_edge("step", END)
    return builder.compile()


def _receipt(payload: dict) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "project_id": PROJECT_ID,
        "agent_id": AGENT_ID,
        "external_trace_id": payload.get("external_trace_id"),
        "status": "completed",
        "span_count": len(payload.get("spans", [])),
        "llm_call_count": 0,
        "tool_call_count": 0,
        "span_id_map": {s["span_id"]: str(uuid.uuid4()) for s in payload.get("spans", [])},
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def test_langgraph_sync_and_stream_forward_api_key() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(201, json=_receipt(body))

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=PROJECT_ID,
        agent_id=AGENT_ID,
        api_key=FAKE_API_KEY,
        on_error="raise",
    ) as client:
        transport = HTTPTransport(client.config, transport=httpx.MockTransport(handler))
        ig = instrument_graph(_build_graph(), client=client, transport=transport)
        assert ig.invoke({"value": 1}) == {"value": 2}
        with closing(ig.stream({"value": 5}, stream_mode="updates")) as chunks:
            assert len(list(chunks)) == 1
        transport.close()

    assert len(captured) == 2
    for req in captured:
        assert req.headers["X-API-Key"] == FAKE_API_KEY
        assert FAKE_API_KEY not in str(req.url)
        assert FAKE_API_KEY not in req.content.decode("utf-8")


def test_langgraph_async_and_astream_forward_api_key() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(201, json=_receipt(body))

    async def run() -> None:
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=PROJECT_ID,
            agent_id=AGENT_ID,
            api_key=FAKE_API_KEY,
            on_error="raise",
        ) as client:
            async_transport = AsyncHTTPTransport(
                client.config,
                transport=httpx.MockTransport(handler),
            )
            ig = instrument_graph(_build_graph(), client=client, async_transport=async_transport)
            assert await ig.ainvoke({"value": 10}) == {"value": 11}
            count = 0
            async for _ in ig.astream({"value": 20}, stream_mode="updates"):
                count += 1
            assert count == 1
            await async_transport.close()

    asyncio.run(run())
    assert len(captured) == 2
    for req in captured:
        assert req.headers["X-API-Key"] == FAKE_API_KEY
        assert FAKE_API_KEY not in str(req.url)
        assert FAKE_API_KEY not in req.content.decode("utf-8")
