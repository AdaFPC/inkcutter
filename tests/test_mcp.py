"""MCP server tests: in-process JSON-RPC against the virtual machine."""

import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link.mcp_server import InkCutterServer  # noqa: E402

try:
    import inkex                                    # noqa: F401
    HAVE_INKEX = True
except ImportError:                                 # pragma: no cover
    HAVE_INKEX = False

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="12in" height="12in" '
       'viewBox="0 0 12 12"><rect x="1" y="1" width="1" height="1"/></svg>')


class McpServerTest(unittest.TestCase):
    def setUp(self):
        self.server = InkCutterServer()
        fd, self.svg_path = tempfile.mkstemp(suffix=".svg")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(SVG)

    def tearDown(self):
        os.remove(self.svg_path)

    def rpc(self, method, params=None, msg_id=1):
        msg = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            msg["params"] = params
        reply = self.server.handle(msg)
        self.assertIsNotNone(reply)
        self.assertNotIn("error", reply, reply)
        return reply["result"]

    def call(self, name, args=None):
        result = self.rpc("tools/call",
                          {"name": name, "arguments": args or {}})
        self.assertIn("content", result)
        return result["content"][0]["text"]

    def call_expect_error(self, name, args=None):
        result = self.rpc("tools/call",
                          {"name": name, "arguments": args or {}})
        self.assertTrue(result.get("isError"), result)
        return result["content"][0]["text"]

    def test_initialize(self):
        result = self.rpc("initialize", {})
        self.assertEqual(result["serverInfo"]["name"], "inkcutter")
        self.assertIn("tools", result["capabilities"])

    def test_tools_listed(self):
        result = self.rpc("tools/list", {})
        names = [t["name"] for t in result["tools"]]
        for expected in ("list_machines", "machine_status", "preview_svg",
                         "cut_svg", "job_state", "cancel_job"):
            self.assertIn(expected, names)

    def test_list_machines(self):
        text = self.call("list_machines")
        self.assertIn("auto ->", text)

    def test_machine_status_virtual(self):
        text = self.call("machine_status", {"port": "virtual"})
        self.assertIn("transport: virtual", text)
        self.assertIn("dial:", text)

    @unittest.skipUnless(HAVE_INKEX, "inkex not available")
    def test_preview_svg(self):
        text = self.call("preview_svg", {"path": self.svg_path})
        self.assertIn("1 objects", text)
        self.assertIn("fits", text)

    def test_preview_missing_file(self):
        text = self.call_expect_error("preview_svg", {"path": "Z:/nope.svg"})
        self.assertIn("not found", text)

    def test_cut_refused_without_confirm(self):
        text = self.call("cut_svg", {"path": self.svg_path, "pressure": 157})
        self.assertIn("REFUSED", text)

    def test_cut_refused_without_pressure(self):
        text = self.call_expect_error("cut_svg",
                                      {"path": self.svg_path, "confirm": True})
        self.assertIn("pressure", text)

    @unittest.skipUnless(HAVE_INKEX, "inkex not available")
    def test_cut_runs_on_virtual_machine(self):
        text = self.call("cut_svg", {"path": self.svg_path, "pressure": 157,
                                     "port": "virtual", "confirm": True,
                                     "wait": False})
        self.assertIn("job started", text)
        deadline = time.time() + 60
        state = {}
        while time.time() < deadline:
            state = json.loads(self.call("job_state"))
            if state["phase"] in ("done", "failed"):
                break
            time.sleep(0.1)
        self.assertEqual(state["phase"], "done", state)
        self.assertIn("cuts=1", state["result"])

    @unittest.skipUnless(HAVE_INKEX, "inkex not available")
    def test_single_job_guard(self):
        self.call("cut_svg", {"path": self.svg_path, "pressure": 157,
                              "port": "virtual", "confirm": True,
                              "wait": False})
        deadline = time.time() + 60
        state = {}
        while time.time() < deadline:
            state = json.loads(self.call("job_state"))
            if state["phase"] in ("done", "failed"):
                break
            time.sleep(0.1)
        self.assertEqual(state["phase"], "done")

    def test_cancel_with_no_job(self):
        self.assertIn("no job", self.call("cancel_job"))

    def test_unknown_tool(self):
        text = self.call_expect_error("teleport_svg", {})
        self.assertIn("unknown tool", text)

    def test_unknown_method(self):
        msg = {"jsonrpc": "2.0", "id": 9, "method": "widgets/list"}
        reply = self.server.handle(msg)
        self.assertEqual(reply["error"]["code"], -32601)

    def test_notification_returns_none(self):
        self.assertIsNone(self.server.handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))


class MalformedInputTest(unittest.TestCase):
    """A broken client must not kill the stdio loop (handle() used msg.get
    before any type check, so json.loads("5") crashed the server)."""

    def setUp(self):
        self.server = InkCutterServer()

    def test_non_object_json_is_rejected_not_raised(self):
        for bad in (5, "hello", None, [1, 2]):
            reply = self.server.handle(bad)
            self.assertEqual(reply["error"]["code"], -32600)

    def test_stdin_garbage_gets_parse_error_reply(self):
        proc = __import__("subprocess").run(
            [sys.executable, "-m", "cricut_link.mcp_server"],
            input="this is not json\n", capture_output=True, text=True,
            timeout=30, cwd=os.path.join(os.path.dirname(__file__), ".."))
        self.assertIn("-32700", proc.stdout)


class ProtocolNegotiationTest(unittest.TestCase):
    """initialize must echo a supported protocolVersion and fall back to
    ours for unknown ones - the server previously hard-answered one value
    and never looked at the client's request."""

    def setUp(self):
        self.server = InkCutterServer()

    def _init(self, params=None):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
        if params is not None:
            msg["params"] = params
        return self.server.handle(msg)["result"]["protocolVersion"]

    def test_supported_version_is_echoed(self):
        self.assertEqual(self._init({"protocolVersion": "2024-11-05"}),
                         "2024-11-05")

    def test_unknown_version_falls_back_to_ours(self):
        self.assertEqual(self._init({"protocolVersion": "2099-01-01"}),
                         "2024-11-05")

    def test_missing_params_defaults(self):
        self.assertEqual(self._init(None), "2024-11-05")


if __name__ == "__main__":
    unittest.main()
