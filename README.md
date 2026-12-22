# Agent Windows Lab

[![Windows proof](https://github.com/yyzquwu/agent-windows-lab/actions/workflows/windows-proof.yml/badge.svg)](https://github.com/yyzquwu/agent-windows-lab/actions/workflows/windows-proof.yml)

When an agent fails on Windows, I want to know which part broke. Did a shell change an argument? Did Python write a different newline? Could Node see the same Desktop folder as the user?

I built this lab to isolate those questions and give upstream maintainers a small reproduction with the machine details removed.

## Reproduce one issue

From PowerShell in the repository root, use Python 3.11 or 3.13 to check how a child process writes to stdout.

```powershell
python .\scripts\run_agent_windows_lab.py --case stdio --out .\artifacts --redact --json
python .\scripts\verify_redacted_report.py .\artifacts\agent-windows-lab-report.json
```

Open `artifacts/agent-windows-lab-report.md` for the readable report. The matching JSON file is written even without `--json`, which also prints it to the terminal. A failed check returns exit code 1. Warnings flag observations worth investigating.

On my [first Windows 11 run](docs/upstream-notes.md), text-mode stdout emitted CRLF, a child Python process defaulted to `cp1252`, and a 416-character nested path failed. Those results describe that machine. The focused checks include environment details so you can compare yours.

## Diagnose a failure from an agent

If an MCP client hangs during initialization, first check how the local Python process frames messages. Run these commands from PowerShell in this checkout with Python 3.11+.

```powershell
python -m pip install .
agent-windows-lab --describe
'{}' | agent-windows-lab --call list_probes
'{"cases":["mcp","python-argv"]}' | agent-windows-lab --call diagnose_windows
```

If `text_has_crlf` and `binary_is_lf` are both true, text mode changed the newline. If `initialize_roundtrip` is also true, the local binary framing probe succeeded. Check how the failing program writes to stdout. This probe uses a small Python child and does not contact your actual server.

For a local [MCP](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) client, install `python -m pip install ".[mcp]"` from this checkout. Use the installed executable's full path if the client cannot find it on PATH.

```json
{"mcpServers":{"windows-lab":{"command":"agent-windows-lab","args":["--mcp"]}}}
```

- `list_probes` maps symptoms to seven focused cases. `diagnose_windows` accepts 1–8 case names and runs each requested check once. It can create temporary files and start fixed Python children. It never runs a supplied command, starts a browser or saves a report.
- Results include status counts, boolean evidence and a suggested next step. Paths, raw logs and command output stay local. Inspect each check, including `warn` and `skip`. A failed probe preserves evidence from the others.
- In `environment`, `running_interpreter` reports whether the current interpreter has an executable path. `python_on_path` checks for `python.exe` on Windows or `python` elsewhere in absolute PATH entries only. Windows may still find Python in the launching application's directory when this field is false.
- `--call` reads one UTF-8 JSON object up to 64 KiB. A completed diagnostic exits 0, even if a probe failed. Invalid requests exit 2. Python integrations can import `list_probes` and `diagnose_windows` from `agent_windows_lab.agent`.

## Choose a case

Repeat `--case` to combine checks, or omit it for the full suite.

| Cases | What I’m checking |
| --- | --- |
| `stdio`, `mcp` | Newlines and JSON-RPC framing over standard streams |
| `subprocess`, `shell`, `encoding` | Argument quoting, working directories, Unicode, and child-process output |
| `python-argv`, `python-encoding` | Isolate Python argument and Unicode round trips without Node or shell probes |
| `paths`, `filesystem` | Spaces, Unicode, long paths, and Windows Desktop resolution, including visibility from Node |
| `environment`, `browser` | Runtime and browser tooling available on the machine |
| `mcp-python-sdk-session` | Session lifecycle with the Python `mcp` package installed |
| `browser-use-mcp` | Startup and browser tool calls through an explicitly configured external command |

Run `python -m unittest discover -s tests` for the unit tests. The [Windows workflow](.github/workflows/windows-proof.yml) runs them alongside the report checks.

## Prepare an issue

```powershell
python .\scripts\run_agent_windows_lab.py --case filesystem --case mcp --issue-target modelcontextprotocol-servers --out .\artifacts\filesystem
python .\scripts\verify_shareable_artifact.py .\artifacts\filesystem
```

`--issue-target` turns on redaction and adds `agent-windows-lab-issue.md` beside the two reports. Run the harness with `--help` to list targets, including the Python and TypeScript SDKs, Playwright MCP, and Browser Use. I review the files before sharing them because path checks can miss machine-specific details.

With the GitHub CLI configured, I can also search for open issues and prepare a local comment draft. The selector checks the [contribution log](docs/contribution-log.json) for duplicates. The [research matrix](docs/research-matrix.md) explains which projects I track.

```powershell
python .\scripts\select_upstream_target.py --out .\artifacts\target-selection --comment-template
python .\scripts\verify_shareable_artifact.py .\artifacts\target-selection
```

<details>
<summary>Configure the optional Browser Use check</summary>

`AGENT_WINDOWS_LAB_BROWSER_USE_MCP_COMMAND` accepts a JSON argument array, for example `["uvx", "--from", "browser-use[cli]", "browser-use", "--mcp"]`. Setting it allows the harness to launch that command. The probe for [browser-use#4846](https://github.com/browser-use/browser-use/issues/4846) compares an unset `OPENAI_API_KEY` with a dummy key. Use `AGENT_WINDOWS_LAB_BROWSER_USE_MCP_DUMMY_OPENAI_KEY` only to test a different dummy format.

For a source checkout, set `AGENT_WINDOWS_LAB_BROWSER_USE_MCP_CWD` to its directory. The startup check runs there. For the key comparison, `python -m browser_use.mcp` runs in an isolated directory with the checkout on `PYTHONPATH` to keep the local `.env` out of the baseline. Commands like `uv run` keep their working directory. Set `AGENT_WINDOWS_LAB_BROWSER_USE_MCP_ISOLATE_CWD` to `true` or `false` to override that choice.

</details>
