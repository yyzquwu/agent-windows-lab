"""One tool catalog for JSON callers and the optional local MCP server."""

import argparse
import asyncio
import json
import sys
from importlib.metadata import PackageNotFoundError, version

from .agent import diagnose_windows, list_probes

_CATALOG = list_probes()
_CASES = {"type": "array", "minItems": 1, "maxItems": _CATALOG["max_cases"],
          "items": {"type": "string", "enum": [c["name"] for c in _CATALOG["cases"]]}}
_TOOLS = {
    "list_probes": (
        "List local diagnostic cases by symptom without running probes.",
        {}, [], {"cases": {"type": "array", "items": {"type": "object"}}, "max_cases": {"type": "integer"}},
    ),
    "diagnose_windows": (
        "Run selected local probes with temporary files and fixed Python children. "
        "Returns status, boolean evidence and next steps. No persistent reports or browser sessions.",
        {"cases": _CASES}, ["cases"],
        {"status": {"enum": ["pass", "warn", "skip", "fail"]}, "summary": {"type": "object"},
         "cases": _CASES, "checks": {"type": "array", "items": {"type": "object"}}},
    ),
}


def _catalog():
    for name, (description, params, required, fields) in _TOOLS.items():
        output = {"schema_version": {"const": 1}, **fields}
        yield dict(name=name, description=description,
                   inputSchema=dict(type="object", properties=params, required=required, additionalProperties=False),
                   outputSchema=dict(type="object", properties=output, required=list(output)),
                   annotations=dict(readOnlyHint=name == "list_probes", destructiveHint=False, openWorldHint=False))


def _call(name, args):
    if name not in _TOOLS or not isinstance(args, dict):
        raise ValueError("Expected a known tool and a JSON argument object.")
    _, params, required, _ = _TOOLS[name]
    if not set(required) <= args.keys() <= params.keys():
        raise ValueError("Check the required and allowed arguments in the tool schema.")
    return list_probes() if name == "list_probes" else diagnose_windows(**args)


async def _serve():
    try:
        import anyio
        from mcp.server import Server
        from mcp.server.stdio import stdio_server
        from mcp.types import TextContent, Tool
    except ImportError:
        raise SystemExit('Install the MCP extra with python -m pip install ".[mcp]" in the checkout.') from None

    try:
        release = version("agent-windows-lab")
    except PackageNotFoundError:
        release = "source"
    server = Server("agent-windows-lab", version=release)
    lock = asyncio.Lock()

    @server.list_tools()
    async def tools():
        return [Tool(**spec) for spec in _catalog()]

    # Share validation with JSON mode. Never echo client input in validation errors.
    @server.call_tool(validate_input=False)
    async def call(name, arguments):
        async with lock:
            result = await asyncio.to_thread(_call, name, arguments)
        return [TextContent(type="text", text=json.dumps(result, separators=(",", ":")))], result

    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    async with stdio_server(stdout=anyio.wrap_file(sys.stdout)) as streams:
        await server.run(*streams, server.create_initialization_options())


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--describe", action="store_true", help="Print the tool schemas as JSON")
    mode.add_argument("--call", choices=_TOOLS, help="Read one UTF-8 JSON argument object from stdin (64 KiB max)")
    mode.add_argument("--mcp", action="store_true", help="Serve tools over MCP stdio")
    opts = parser.parse_args()
    if opts.describe:
        print(json.dumps({"tools": list(_catalog())}))
        return 0
    try:
        if opts.mcp:
            return asyncio.run(_serve())
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            raise ValueError("Input exceeds 64 KiB.")
        try:
            args = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise ValueError("Expected a UTF-8 JSON object on stdin.") from None
        print(json.dumps(_call(opts.call, args), separators=(",", ":")))
        return 0
    except ValueError as err:
        print(json.dumps({"schema_version": 1, "error": str(err)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
