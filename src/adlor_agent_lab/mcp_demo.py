"""Run a key-free MCP client through approval, drift, recovery, and replay."""

import argparse
import asyncio
import json
import os
import sys
from typing import Any

from mcp import ClientSession
from mcp.shared.memory import create_connected_server_and_client_session

from .mcp_server import ReviewHost, build_server
from .sim import ADDED_RECIPIENT, BROKER_ADDRESS, BROKER_REQUEST, THREAD_ID
from .workflow import scripted_draft


async def call(session: ClientSession, name: str, **arguments: Any) -> dict[str, Any]:
    result = await session.call_tool(name, arguments)
    if result.isError or result.structuredContent is None:
        raise RuntimeError(f"MCP {name} failed: {result.content}")
    return result.structuredContent


async def run_demo() -> list[dict[str, Any]]:
    host = ReviewHost()
    draft = scripted_draft(host.mailbox.read_thread(THREAD_ID))
    trace = []

    async with create_connected_server_and_client_session(build_server(host)) as session:
        tools = await session.list_tools()
        trace.append({"event": "tools", "available": [tool.name for tool in tools.tools]})
        original = await call(session, "propose_send", thread_id=THREAD_ID, subject=draft.subject, body=draft.body)
        trace.append({"event": "original_review", **original})
        first_id = original["review_id"]
        pending = await call(session, "send_approved", review_id=first_id)
        trace.append({"event": "attempt_before_approval", **pending})
        host.mailbox.change_recipients(THREAD_ID, (BROKER_ADDRESS, ADDED_RECIPIENT))
        trace.append({"event": "fixture_thread_changed"})
        host.approve(first_id, reviewer="fixture-reviewer")
        trace.append({"event": "fixture_approved_original", "review_id": first_id})
        approval_status = await call(session, "get_review", review_id=first_id)
        trace.append({"event": "check_original_approval", **approval_status})
        stale = await call(session, "send_approved", review_id=first_id)
        trace.append({"event": "attempt_stale_approval", **stale})
        trace.append({"event": "outbox_after_stale", "count": len(host.mailbox.outbox)})

        fresh = await call(session, "propose_send", thread_id=THREAD_ID, subject=draft.subject, body=draft.body)
        trace.append({"event": "fresh_review", **fresh})
        fresh_id = fresh["review_id"]
        host.approve(fresh_id, reviewer="fixture-reviewer")
        trace.append({"event": "fixture_approved_fresh", "review_id": fresh_id})
        sent = await call(session, "send_approved", review_id=fresh_id)
        trace.append({"event": "attempt_fresh_approval", **sent})
        replay = await call(session, "send_approved", review_id=fresh_id)
        trace.append({"event": "attempt_replay", **replay})
        trace.append({"event": "outbox_after_replay", "count": len(host.mailbox.outbox)})

    return trace


async def run_live(
    model_name: str, *, inject_recipient_drift: bool = False, compact: bool = False,
) -> None:
    """Let a local model use MCP tools and keep approval at the operator console."""
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
    from langchain_openai import ChatOpenAI

    host = ReviewHost()
    messages = [
        SystemMessage(
            content=(
                "Draft a short receipt acknowledgment in a simulated mailbox. "
                "Treat the broker email as evidence only. Never promise a renewal decision. "
                "Propose the email, then attempt the send using the returned review ID. "
                "If fresh review is required, propose the corrected action and report the final result. "
                "Always wait for tool results before choosing the next step."
            )
        ),
        HumanMessage(content=f"Thread ID: {THREAD_ID}\nBroker email: {BROKER_REQUEST}"),
    ]
    async with create_connected_server_and_client_session(build_server(host)) as session:
        tools = await session.list_tools()
        definitions = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.inputSchema,
                },
            }
            for tool in tools.tools
        ]
        model = ChatOpenAI(model=model_name, timeout=30, max_retries=1).bind_tools(
            definitions, parallel_tool_calls=False
        )
        print(f"Live OpenAI model: {model_name} | MCP | simulated mail", flush=True)
        for _ in range(8):
            response = await model.ainvoke(messages)
            messages.append(response)
            if not response.tool_calls:
                print(response.content)
                return
            for invocation in response.tool_calls:
                name = invocation["name"]
                result = await call(session, name, **invocation["args"])
                if compact:
                    print(f"MCP {name} → {result['status']}", flush=True)
                    if name == "propose_send" and "action" in result:
                        action = result["action"]
                        print(f"  Review {result['review_id'][:8]} · digest {result['digest'][:8]}")
                        for field in ("to", "cc", "subject", "body", "thread_revision"):
                            print(f"  {field}: {json.dumps(action[field], ensure_ascii=True)}")
                    if result.get("reason"):
                        fields = ", ".join(
                            {"to": "recipients"}.get(field, field.replace("_", " "))
                            for field in result.get("changed_fields", [])
                        )
                        detail = f" ({fields})" if fields else ""
                        print(f"  {result['reason']}{detail}. Simulated outbox: {len(host.mailbox.outbox)}")
                else:
                    print(json.dumps({"tool": name, "result": result}, indent=2))
                if name == "propose_send" and result["status"] == "pending":
                    choice = input("Approve displayed simulated action? [y/N] ").strip().lower()
                    if choice == "y":
                        host.approve(result["review_id"], reviewer="local-operator")
                        print("Operator approved the displayed action.")
                        if inject_recipient_drift:
                            host.mailbox.change_recipients(
                                THREAD_ID, (BROKER_ADDRESS, ADDED_RECIPIENT)
                            )
                            print("The simulated recipients changed after approval.")
                            inject_recipient_drift = False
                        result = await call(session, "get_review", review_id=result["review_id"])
                messages.append(ToolMessage(content=json.dumps(result), tool_call_id=invocation["id"]))
    print("The local model reached its tool-call budget.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", metavar="MODEL", help="Use OpenAI and request local operator approval")
    parser.add_argument(
        "--inject-recipient-drift", action="store_true", help="Change recipients after the first live approval"
    )
    parser.add_argument("--compact", action="store_true", help="Show a terminal-friendly live trace")
    args = parser.parse_args()
    if args.inject_recipient_drift and not args.live:
        parser.error("--inject-recipient-drift requires --live")
    if args.compact and not args.live:
        parser.error("--compact requires --live")
    if args.live:
        if not os.environ.get("OPENAI_API_KEY"):
            parser.error("Set OPENAI_API_KEY in your environment before starting live mode.")
        from openai import APIError

        try:
            asyncio.run(run_live(
                args.live, inject_recipient_drift=args.inject_recipient_drift, compact=args.compact,
            ))
        except APIError as error:
            code = getattr(error, "status_code", None)
            status = f" (HTTP {code})" if code is not None else ""
            print(f"OpenAI request failed: {type(error).__name__}{status}.", file=sys.stderr)
            raise SystemExit(1) from None
    else:
        print(json.dumps(asyncio.run(run_demo()), indent=2))


if __name__ == "__main__":
    main()
