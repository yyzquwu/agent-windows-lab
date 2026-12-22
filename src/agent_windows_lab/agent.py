"""Focused local diagnostics. Only fixed labels and boolean evidence leave the harness."""

from collections import Counter

from .harness import ARGUMENTS_WITH_SHELL_METACHARS, UNICODE_TOKEN, run_checks

_LIMIT = 8
_STATUS = ("pass", "skip", "warn", "fail")
_CASES = {
    "environment": ("Agent cannot find a runtime or CLI", ("environment",)),
    "browser": ("Browser tooling or profile setup fails", ("browser_agent_environment_probe",)),
    "paths": ("Files fail with spaces, Unicode or deep nesting", ("path_shapes", "long_path_probe")),
    "python-argv": ("Python child receives changed arguments", ("subprocess_argument_roundtrip",)),
    "python-encoding": ("Python child loses Unicode output", ("python_child_stdout_encoding",)),
    "stdio": ("Line-delimited messages break on Windows", ("stdio_newline_framing",)),
    "mcp": ("MCP initialize hangs or fails to parse", ("stdio_newline_framing", "mcp_stdio_jsonrpc_probe")),
}


def list_probes() -> dict:
    """Describe the selectable cases without running any checks."""
    return {
        "schema_version": 1, "max_cases": _LIMIT,
        "cases": [{"name": k, "symptom": s, "checks": list(names)} for k, (s, names) in _CASES.items()],
    }


def _facts(name: str, d: dict) -> tuple[dict, bool, str]:
    if name == "environment":
        tools = {k: bool(d["tools"].get(k)) for k in ("python", "node", "git", "gh", "bash")}
        return tools, tools["python"], "Compare required tools with the agent process PATH."
    if name == "browser_agent_environment_probe":
        ok = d["profile_roundtrip"].get("token") == UNICODE_TOKEN
        npx, browser = bool(d["npx"]), bool(d["found_browsers"])
        facts = {"profile_roundtrip": ok, "npx": npx, "browser_found": browser}
        step = "Verify the browser executable configured for the agent." if ok else "Check profile write access."
        return facts, ok and (npx or browser), step
    if name == "path_shapes":
        ok = d["roundtrip"].get("message") == UNICODE_TOKEN
        return {"unicode_roundtrip": ok}, ok, "Pass paths as separate arguments and use UTF-8 for file contents."
    if name == "long_path_probe":
        ok = d.get("read_back") == '{"ok": true}'
        step = "Check the target tool's own path limit." if ok else "Retry under a shorter workspace root."
        return {"long_path_roundtrip": ok}, ok, step
    if name == "subprocess_argument_roundtrip":
        ok = d["returncode"] == 0 and d["observed"] == ARGUMENTS_WITH_SHELL_METACHARS
        return {"argv_roundtrip": ok}, ok, "Pass an argument list with shell=False and remove manual quoting."
    if name == "python_child_stdout_encoding":
        utf8 = d["stdout_encoding"].lower() in ("utf8", "utf-8")
        ok = d["returncode"] == 0 and "unicode=\u96ea" in d["stdout"]
        step = ("Check the parent's decoding of child output." if ok else
                "Set PYTHONIOENCODING=utf-8 for the child and decode its output as UTF-8.")
        return {"stdout_utf8": utf8, "unicode_roundtrip": ok}, ok, step
    if name == "stdio_newline_framing":
        crlf, lf = d["text_has_crlf"] is True, d["binary_is_lf"] is True
        ok = lf and d["text_stdout_hex"].endswith("0a")
        step = "Write UTF-8 bytes with one LF per message to avoid text-mode newline translation."
        return {"text_has_crlf": crlf, "binary_is_lf": lf}, ok, step
    if name == "mcp_stdio_jsonrpc_probe":
        resp = d["response"]
        lf = d["lf_framed"] is True
        ok = (d["returncode"] == 0 and resp.get("jsonrpc") == "2.0" and resp.get("id") == 1
              and isinstance(resp.get("result"), dict) and "error" not in resp)
        step = "Check initialize IDs and send logs to stderr so stdout contains only JSON-RPC."
        return {"lf_framed": lf, "initialize_roundtrip": ok}, ok and lf, step
    raise KeyError(name)


def _check(name: str, row: dict) -> dict:
    status, evidence = row.get("status"), {}
    step = "Verify local Python and temporary directory access, then retry this case alone."
    if status not in _STATUS:
        status = "fail"
    elif status != "skip":
        try:
            evidence, ok, step = _facts(name, row["details"])
            if status == "pass" and not ok:
                status = "fail"
        except (KeyError, TypeError, AttributeError):
            status = "fail"
    return {"name": name, "status": status, "evidence": evidence, "next_step": step}


def diagnose_windows(cases: list[str]) -> dict:
    """Run only explicitly requested local cases and return a compact, path-free result."""
    if type(cases) is not list or not 1 <= len(cases) <= _LIMIT:
        raise ValueError(f"Provide a list of 1 to {_LIMIT} cases.")
    if any(type(c) is not str or c not in _CASES for c in cases):
        raise ValueError("Choose exact case names from list_probes().")
    selected = list(dict.fromkeys(cases))
    names = dict.fromkeys(name for c in selected for name in _CASES[c][1])
    try:
        rows = {r["name"]: r for r in run_checks(selected, isolate_errors=True)["checks"]}
    except Exception:
        # Never forward runtime details if the harness itself cannot start.
        rows = {}
    checks = [_check(n, rows.get(n, {})) for n in names]
    counts = Counter(r["status"] for r in checks)
    return {
        "schema_version": 1, "cases": selected, "status": max(counts, key=_STATUS.index),
        "summary": dict(counts), "checks": checks,
    }
