"""Exercise the approval guard across a real MCP client/server session."""

import asyncio
import sys
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

from adlor_agent_lab.mcp_demo import call, run_demo
from adlor_agent_lab.mcp_server import ReviewHost, build_server
from adlor_agent_lab.sim import THREAD_ID

TOOLS = {"propose_send", "get_review", "send_approved"}


def test_mcp_client_observes_pending_stale_fresh_and_replay():
    trace = {event["event"]: event for event in asyncio.run(run_demo())}

    assert set(trace["tools"]["available"]) == TOOLS
    assert trace["attempt_before_approval"]["status"] == "pending"
    assert trace["check_original_approval"]["status"] == "approved"
    assert trace["attempt_stale_approval"]["status"] == "needs_review"
    assert trace["attempt_stale_approval"]["reason"] == "StaleApproval"
    assert set(trace["attempt_stale_approval"]["changed_fields"]) == {"to", "thread_revision"}
    assert trace["outbox_after_stale"]["count"] == 0
    assert trace["fresh_review"]["digest"] != trace["original_review"]["digest"]
    assert trace["attempt_fresh_approval"]["status"] == "sent"
    assert trace["attempt_fresh_approval"]["action"] == trace["fresh_review"]["action"]
    assert trace["attempt_replay"]["status"] == "replayed"
    assert trace["outbox_after_replay"]["count"] == 1


def test_mcp_approval_is_outside_the_client_tool_surface():
    async def verify_boundary():
        host = ReviewHost()
        async with create_connected_server_and_client_session(build_server(host)) as session:
            review = await call(
                session, "propose_send", thread_id=THREAD_ID, subject="Renewal", body="Received."
            )
            review_id = review["review_id"]
            attempted_approval = await session.call_tool("approve", {"review_id": review_id})
            assert attempted_approval.isError
            assert (await call(session, "get_review", review_id=review_id))["status"] == "pending"
            assert not host.mailbox.outbox

            host.approve(review_id, reviewer="operator")
            assert (await call(session, "get_review", review_id=review_id))["status"] == "approved"
            sent = await call(session, "send_approved", review_id=review_id)
            assert sent["action"] == review["action"]
            assert host.mailbox.outbox[0].action.body == "Received."

    asyncio.run(verify_boundary())


def test_stdio_server_exposes_guarded_tools():
    async def verify_stdio():
        parameters = StdioServerParameters(
            command=sys.executable, args=["-m", "adlor_agent_lab.mcp_server"]
        )
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=5)) as session:
                await session.initialize()
                assert {tool.name for tool in (await session.list_tools()).tools} == TOOLS
                result = await call(
                    session, "propose_send", thread_id=THREAD_ID, subject="Renewal", body="Received."
                )
                pending = await call(session, "send_approved", review_id=result["review_id"])
                assert pending["status"] == "pending"

    asyncio.run(asyncio.wait_for(verify_stdio(), timeout=12))
