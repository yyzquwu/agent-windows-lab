import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_windows_lab.agent import _PROBES, diagnose_windows, list_probes
from agent_windows_lab.harness import CASE_CHECKS, CheckResult

RUN = "agent_windows_lab.agent._check"
PRIVATE = r"C:\Users\private-host\secret-command"


class AgentTests(unittest.TestCase):
    @patch(RUN)
    def test_discovery_matches_focused_harness_checks(self, run):
        catalog = list_probes()
        run.assert_not_called()
        self.assertEqual(catalog["schema_version"], 1)
        cases = {c["name"]: c for c in catalog["cases"]}
        self.assertEqual(set(cases), {"environment", "paths", "browser", "stdio", "mcp",
                                     "python-argv", "python-encoding"})
        for name, case in cases.items():
            self.assertTrue(case["symptom"])
            self.assertEqual(case["checks"], [fn.__name__.removeprefix("check_") for fn in CASE_CHECKS[name]])

    @patch(RUN)
    def test_rejects_unsafe_inputs_before_dispatch(self, run):
        invalid = [None, "stdio", [], {}, ("stdio",), [None], [[]], [True], [{"command": PRIVATE}],
                   ["stdio"] * (list_probes()["max_cases"] + 1)]
        for name in ("all", "browser-use-mcp", "mcp-python-sdk-session", "encoding", "filesystem",
                     "subprocess", "shell", "MCP", PRIVATE):
            invalid.append(["stdio", name])
        for cases in invalid:
            with self.assertRaises(ValueError) as err:
                diagnose_windows(cases)
            self.assertNotIn(PRIVATE, str(err.exception))
        run.assert_not_called()

    @patch.dict(os.environ, {"AGENT_WINDOWS_LAB_BROWSER_USE_MCP_COMMAND": "invalid"})
    @patch("agent_windows_lab.harness._json_env_list", side_effect=AssertionError)
    def test_real_stdio_mcp_deduplicate_and_ignore_external_command(self, env):
        result = diagnose_windows(["stdio", "mcp", "stdio"])
        env.assert_not_called()
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(result["cases"], ["stdio", "mcp"])
        stdio, mcp = result["checks"]
        self.assertIn(stdio["status"], ("pass", "warn"))
        self.assertTrue(stdio["evidence"]["binary_is_lf"])
        self.assertEqual(mcp["status"], "pass")
        self.assertEqual(mcp["evidence"], {"lf_framed": True, "initialize_roundtrip": True})
        self.assertEqual(result["status"], stdio["status"])
        self.assertEqual(sum(result["summary"].values()), 2)
        self.assertNotIn("_hex", json.dumps(result))

    def test_real_python_only(self):
        argv, encoding = diagnose_windows(["python-argv", "python-encoding"])["checks"]
        self.assertEqual(argv["evidence"], {"argv_roundtrip": True})
        self.assertIn(encoding["status"], ("pass", "warn"))
        self.assertEqual(encoding["evidence"]["unicode_roundtrip"], encoding["status"] == "pass")

    @patch.dict(os.environ, {"PATH": ""})
    def test_running_interpreter_does_not_imply_python_on_path(self):
        result = diagnose_windows(["environment"])
        self.assertEqual(result["status"], "warn")
        tools = result["checks"][0]["evidence"]
        self.assertTrue(tools["running_interpreter"])
        self.assertFalse(tools["python_on_path"])
        self.assertIn("absolute PATH entries", result["checks"][0]["next_step"])

    def test_python_on_absolute_path(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as folder, patch.dict(os.environ, {"PATH": folder}):
            exe = Path(folder) / ("python.exe" if os.name == "nt" else "python")
            exe.touch(mode=0o755)
            result = diagnose_windows(["environment"])
            self.assertTrue(result["checks"][0]["evidence"]["python_on_path"])
            self.assertNotIn(folder, json.dumps(result))

    @patch.dict(_PROBES, clear=True)
    def test_only_known_checks_and_boolean_facts_survive(self):
        d = dict(tools={"python": PRIVATE}, stdout=PRIVATE, stdout_encoding=PRIVATE, stderr=PRIVATE,
                 stdout_hex=PRIVATE, returncode=1, path=PRIVATE, error=PRIVATE, observed=[PRIVATE],
                 roundtrip={"message": PRIVATE}, profile_roundtrip={"token": PRIVATE}, npx=PRIVATE,
                 found_browsers=[PRIVATE], text_has_crlf=PRIVATE, binary_is_lf=PRIVATE,
                 text_stdout_hex=PRIVATE, lf_framed=PRIVATE, response={"result": PRIVATE})
        cases = list_probes()["cases"]
        names = {n for c in cases for n in c["checks"]}
        _PROBES.update({n: Mock(return_value=CheckResult(n, "fail", PRIVATE, d)) for n in names | {PRIVATE}})
        result = diagnose_windows([c["name"] for c in cases])
        _PROBES[PRIVATE].assert_not_called()
        self.assertNotIn("private-host", json.dumps(result))
        self.assertEqual(result["summary"], {"fail": len(names)})
        for row in result["checks"]:
            self.assertEqual(set(row), {"name", "status", "evidence", "next_step"})
            self.assertTrue(row["next_step"])
            self.assertTrue(row["evidence"])
            self.assertTrue(all(type(v) is bool for v in row["evidence"].values()))

    @patch.dict(_PROBES, clear=True)
    def test_skips_and_missing_or_invalid_results_cannot_pass(self):
        row = CheckResult("stdio_newline_framing", "skip", "", {})
        _PROBES[row.name] = Mock(return_value=row)
        self.assertEqual(diagnose_windows(["stdio"])["status"], "skip")
        self.assertEqual(diagnose_windows(["mcp"])["summary"], {"skip": 1, "fail": 1})
        row.status = "pass"
        self.assertEqual(diagnose_windows(["stdio"])["status"], "fail")
        row.details = dict(text_has_crlf=False, binary_is_lf=False, text_stdout_hex="")
        self.assertEqual(diagnose_windows(["stdio"])["status"], "fail")
        row.status = PRIVATE
        self.assertEqual(diagnose_windows(["stdio"])["status"], "fail")

    @patch.dict(_PROBES)
    def test_only_selected_probes_run_once_and_exceptions_stay_local(self):
        env = _PROBES["environment"] = Mock(side_effect=AssertionError)
        browser = _PROBES["browser_agent_environment_probe"] = Mock(side_effect=RuntimeError(PRIVATE))
        result = diagnose_windows(["stdio", "browser", "browser"])
        env.assert_not_called()
        browser.assert_called_once_with()
        self.assertIn(result["checks"][0]["status"], ("pass", "warn"))
        self.assertEqual(result["checks"][1]["status"], "fail")
        self.assertNotIn("private-host", json.dumps(result))

    @patch("agent_windows_lab.harness._run", side_effect=OSError(PRIVATE))
    def test_mcp_keeps_independent_evidence_when_stdio_cannot_launch(self, run):
        result = diagnose_windows(["mcp"])
        self.assertEqual(result["summary"], {"fail": 1, "pass": 1})
        stdio, rpc = result["checks"]
        self.assertEqual(stdio["evidence"], {})
        self.assertTrue(rpc["evidence"]["initialize_roundtrip"])
        self.assertNotIn("private-host", json.dumps(result))

    @patch.dict(_PROBES, clear=True)
    def test_mcp_error_is_not_a_successful_initialize(self):
        response = {"jsonrpc": "2.0", "id": 1, "error": {"message": PRIVATE}}
        frame = CheckResult("stdio_newline_framing", "warn", "",
                            dict(text_has_crlf=True, binary_is_lf=True, text_stdout_hex="0d0a"))
        rpc = CheckResult("mcp_stdio_jsonrpc_probe", "pass", "", dict(response=response, returncode=0, lf_framed=True))
        _PROBES.update({r.name: Mock(return_value=r) for r in (frame, rpc)})
        result = diagnose_windows(["mcp"])
        self.assertEqual(result["summary"], {"warn": 1, "fail": 1})
        self.assertEqual(result["status"], "fail")
        self.assertFalse(result["checks"][1]["evidence"]["initialize_roundtrip"])
        self.assertNotIn("private-host", json.dumps(result))
