"""Verify JSON and real MCP stdio calls without a model or API key."""

import asyncio
import json
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path

# The isolated CI run must exercise the installed wheel. Plain unittest also works from a checkout.
CMD = [sys.executable, *(["-I"] if sys.flags.isolated else []), "-m", "agent_windows_lab.agent_cli"]
SRC = None if sys.flags.isolated else Path(__file__).resolve().parents[1] / "src"
TOOL = "diagnose_windows"
ARGS = {"cases": ["mcp", "stdio"]}
BAD = {"cases": ["mcp"], "command": "private"}


class AgentCliTests(unittest.TestCase):
    def test_json_and_discovery(self):
        def cli(*args, data=b""):
            return subprocess.run([*CMD, *args], input=data, capture_output=True, timeout=60, cwd=SRC)

        schema = cli("--describe")
        self.assertEqual((schema.returncode, schema.stderr), (0, b""))
        tools = json.loads(schema.stdout)["tools"]
        self.assertEqual([t["name"] for t in tools], ["list_probes", TOOL])
        self.assertFalse(tools[-1]["inputSchema"]["additionalProperties"])
        call = ["--call", TOOL]
        run = cli(*call, data=json.dumps(ARGS).encode())
        self.assertEqual((run.returncode, run.stderr), (0, b""))
        result = json.loads(run.stdout)
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(len(result["checks"]), 2)
        self.assertTrue(result["checks"][1]["evidence"]["initialize_roundtrip"])
        self.assertNotIn("_hex", str(result))
        for raw in (b"{", b"[]", b" " * 65537, json.dumps(BAD).encode()):
            err = cli(*call, data=raw)
            self.assertEqual((err.returncode, err.stdout), (2, b""))
            self.assertIn("error", json.loads(err.stderr))
            self.assertNotIn(b"private", err.stderr)

    @unittest.skipUnless(find_spec("mcp"), "Install the mcp extra to test stdio")
    def test_mcp(self):
        asyncio.run(asyncio.wait_for(self.session(), timeout=60))

    async def session(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=CMD[0], args=[*CMD[1:], "--mcp"], cwd=SRC)
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                info = await client.initialize()
                self.assertEqual(info.serverInfo.name, "agent-windows-lab")
                tools = (await client.list_tools()).tools
                self.assertEqual([t.name for t in tools], ["list_probes", TOOL])
                self.assertTrue(all(t.outputSchema and t.annotations.openWorldHint is False for t in tools))
                error = await client.call_tool(TOOL, BAD)
                self.assertTrue(error.isError)
                self.assertNotIn("private", str(error))
                catalog = (await client.call_tool("list_probes", {})).structuredContent
                self.assertNotIn("browser-use-mcp", str(catalog))
                reply = await client.call_tool(TOOL, ARGS)
                self.assertFalse(reply.isError, reply.content)
                data = reply.structuredContent
                self.assertEqual(data, json.loads(reply.content[0].text))
                self.assertEqual(len(data["checks"]), 2)
                self.assertTrue(data["checks"][0]["evidence"]["binary_is_lf"])
                self.assertTrue(data["checks"][1]["evidence"]["lf_framed"])
                self.assertNotIn("_hex", str(data))
                argv = await client.call_tool(TOOL, {"cases": ["python-argv"]})
                self.assertTrue(argv.structuredContent["checks"][0]["evidence"]["argv_roundtrip"])
                forbidden = await client.call_tool(TOOL, {"cases": ["browser-use-mcp"]})
                self.assertTrue(forbidden.isError)
