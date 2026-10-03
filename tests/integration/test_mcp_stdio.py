import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from casework.store.db import make_engine
from casework.store.seed import MAYA, seed_demo
from casework.tools.context import ServiceContext


def _params(tmp_path, caller):
    db = tmp_path / "demo.db"
    seed_demo(make_engine(f"sqlite:///{db.as_posix()}"))
    ctx_file = tmp_path / "ctx.json"
    ctx = ServiceContext("case_m1", "run_m1", MAYA["customer_id"], "operator_demo",
                         datetime.now(timezone.utc) + timedelta(hours=1))
    ctx_file.write_text(json.dumps(ctx.to_json()))
    env = {**os.environ, "CASEWORK_CALLER": caller, "CASEWORK_SERVICE_CONTEXT_FILE": str(ctx_file),
           "DATABASE_URL": f"sqlite:///{db.as_posix()}"}
    return StdioServerParameters(command=sys.executable, args=["-m", "casework.tools.mcp_app"], env=env)


async def _investigator(params):
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            schemas = {t.name: t.input_schema if hasattr(t, "input_schema") else t.inputSchema for t in tools.tools}
            res = await session.call_tool("get_order", {"customer_id": MAYA["customer_id"], "order_id": MAYA["order_id"]})
            foreign = await session.call_tool("get_order", {"customer_id": MAYA["customer_id"], "order_id": "ord_jordan_201"})
            return names, schemas, res, foreign


def test_mcp_stdio_roles_and_scoping(tmp_path):
    names, schemas, res, foreign = asyncio.run(_investigator(_params(tmp_path, "investigator")))
    # role-appropriate tools only: no policy search, no writes
    assert names == {"get_order", "list_payments", "get_shipment", "get_ticket_history"}
    # the service context is never a model-visible argument
    for sch in schemas.values():
        props = set(sch.get("properties", {}))
        assert not props & {"context", "service_context", "run_id", "caller", "expires_at"}
    assert not res.is_error
    assert MAYA["order_id"] in json.dumps(res.content[0].text if hasattr(res.content[0], "text") else str(res.content))
    assert foreign.is_error
    assert "not_found" in str(foreign.content)
