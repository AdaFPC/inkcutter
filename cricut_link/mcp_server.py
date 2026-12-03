r"""MCP server: let agents (OpenCode, Claude, any MCP client) drive the cutter.

Model Context Protocol over stdio: newline-delimited JSON-RPC 2.0. Run it
under Inkscape's bundled Python (SVG parsing needs inkex):

    "C:\Program Files\Inkscape\bin\python.exe" cricut_link/mcp_server.py

OpenCode config (config.toml):

    [mcp_servers.cricut]
    type = "local"
    command = ["C:\\Program Files\\Inkscape\\bin\\python.exe",
               "<path>\\cricut_link\\mcp_server.py"]

Tools:
    list_machines                discovery inventory, no port opened
    machine_status(port)         state, dial, position (brief lock)
    preview_svg(path, area)      dry run: contours, bbox, mat fit
    cut_svg(path, pressure, ...) spawns the job in a thread; REQUIRES
                                 confirm=true; the physical Go press stays the
                                 human-in-the-loop guarantee
    job_state                    poll the running job
    cancel_job                   stop the job (abort + lights off)

Safety invariants (see issue #36): no cut without confirm=true and explicit
pressure; no cut without the machine lock; one job at a time; discovery and
preview never open the machine.
"""

from __future__ import annotations

import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SERVER_INFO = {"name": "inkcutter", "version": "0.3.0"}
PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05",)


def negotiate_protocol(requested):
    """MCP negotiation: echo the client's request when we support it,
    otherwise answer with our version so the client can decide whether
    to continue. Only our own framing is claimed as supported until a
    newer revision is verified against real clients."""
    if requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return SUPPORTED_PROTOCOL_VERSIONS[0]


TOOLS = [
    {
        "name": "list_machines",
        "description": "List serial/Bluetooth ports and flag Cricut machines. "
        "Opens nothing; safe anytime.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "machine_status",
        "description": "Read machine state, material dial and carriage "
        "position. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "port": {
                    "type": "string",
                    "description": "COM port, MAC or 'auto'/'virtual'",
                }
            },
        },
    },
    {
        "name": "preview_svg",
        "description": "Dry-run an SVG: objects, contours, bounding box, mat "
        "fit, warnings. No machine contact.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "area": {
                    "type": "string",
                    "enum": ["selection", "page"],
                    "description": "default: page",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "cut_svg",
        "description": "Cut an SVG on the machine. Requires confirm=true, an "
        "explicit pressure (157 paper, 272 bonded fabric) and "
        "the machine's physical Go press. One job at a time.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "pressure": {"type": "integer", "minimum": 1, "maximum": 400},
                "port": {"type": "string"},
                "area": {"type": "string", "enum": ["selection", "page"]},
                "repeat": {
                    "type": "boolean",
                    "description": "blink Load/Eject when done; Go repeats",
                },
                "unload": {"type": "boolean"},
                "wait": {
                    "type": "boolean",
                    "description": "wait for mat + Go press (default true; "
                    "false only makes sense for the "
                    "virtual machine)",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "must be true to start a cut",
                },
            },
            "required": ["path", "pressure", "confirm"],
        },
    },
    {
        "name": "job_state",
        "description": "Poll the running job: phase, frames done, summary.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "cancel_job",
        "description": "Stop the running job: abort + lights off.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class JobRunner:
    """One job at a time, in a thread, with a cancel flag."""

    def __init__(self):
        self.thread = None
        self.cancelled = threading.Event()
        self.result = None
        self.error = None
        self.summary = ""
        self.frames = (0, 0)
        self.phase = "idle"
        self._lock = threading.Lock()

    def start(self, job, log):
        with self._lock:
            if self.thread and self.thread.is_alive():
                raise RuntimeError("a job is already running (call job_state)")
            from cricut_link.runner import run_job

            self.cancelled.clear()
            self.result = None
            self.error = None
            self.frames = (0, 0)
            self.phase = "starting"

            def progress(done, total):
                self.frames = (done, total)
                self.phase = "cutting"

            def work():
                try:
                    self.result = run_job(
                        job, log=log, progress=progress, cancelled=self.cancelled.is_set
                    )
                    self.phase = "done"
                except Exception as exc:  # noqa: BLE001
                    self.error = str(exc)
                    self.phase = "failed"

            self.thread = threading.Thread(target=work, daemon=True)
            self.thread.start()

    def cancel(self):
        if self.thread and self.thread.is_alive():
            self.cancelled.set()
            return True
        return False

    def shutdown(self, timeout=5.0):
        """Stop a running job and wait for the worker to unwind, so the
        machine sees a controlled close instead of a mid-stream link drop."""
        self.cancelled.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout)

    def state(self):
        info = {
            "phase": self.phase,
            "frames": list(self.frames),
            "summary": self.summary,
            "error": self.error,
        }
        if self.result is not None:
            info["result"] = str(self.result)
        return info


class InkCutterServer:
    def __init__(self, log=None):
        self.log = log or (lambda m: None)
        self.jobs = JobRunner()

    # -- dispatch ------------------------------------------------------------
    def handle(self, msg):
        if not isinstance(msg, dict):
            # JSON-RPC requests are objects; 5 / "x" / null / arrays arrive
            # from broken or hostile clients and must not kill the loop
            return self._error(None, -32600, "not a JSON object")
        method = msg.get("method", "")
        msg_id = msg.get("id")
        try:
            if method == "initialize":
                params = msg.get("params") or {}
                return self._result(
                    msg_id,
                    {
                        "protocolVersion": negotiate_protocol(
                            params.get("protocolVersion")
                        ),
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                )
            if method == "ping":
                return self._result(msg_id, {})
            if method == "tools/list":
                return self._result(msg_id, {"tools": TOOLS})
            if method == "tools/call":
                return self._result(msg_id, self._call_tool(msg.get("params", {})))
            if method == "notifications/initialized":
                return None
            if msg_id is not None:
                return self._error(msg_id, -32601, "unknown method %r" % method)
            return None
        except Exception as exc:  # noqa: BLE001
            if msg_id is not None:
                return self._error(msg_id, -32000, str(exc))
            return None

    @staticmethod
    def _result(msg_id, payload):
        return {"jsonrpc": "2.0", "id": msg_id, "result": payload}

    @staticmethod
    def _error(msg_id, code, message):
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": code, "message": message},
        }

    @staticmethod
    def _text(payload):
        return {"content": [{"type": "text", "text": payload}]}

    def _call_tool(self, params):
        name = params.get("name", "")
        args = params.get("arguments", {}) or {}
        try:
            handler = {
                "list_machines": self._t_list_machines,
                "machine_status": self._t_machine_status,
                "preview_svg": self._t_preview_svg,
                "cut_svg": self._t_cut_svg,
                "job_state": self._t_job_state,
                "cancel_job": self._t_cancel_job,
            }.get(name)
            if handler is None:
                raise ValueError("unknown tool %r" % name)
            return self._text(handler(args))
        except Exception as exc:  # tool-level failure
            return {
                "content": [{"type": "text", "text": "Error: %s" % exc}],
                "isError": True,
            }

    # -- tools ---------------------------------------------------------------
    def _t_list_machines(self, args):
        from cricut_link.drivers import bluetooth_mac, describe_ports, find_cricut_port

        lines = describe_ports() or ["(no active COM ports)"]
        lines.append("")
        lines.append("auto -> %s" % (find_cricut_port("auto") or "(none)"))
        mac = bluetooth_mac()
        if mac:
            lines.append("paired Cricut MAC: %s (RFCOMM channel 6)" % mac)
        return "\n".join(lines)

    def _t_machine_status(self, args):
        from cricut_link.drivers import open_transport
        from cricut_link.locking import machine_lock
        from cricut_link.wire import Session

        port = args.get("port", "auto")
        with machine_lock(port, wait_seconds=10, log=self.log):
            with open_transport(port) as transport:
                session = Session(transport)
                ui = session.interface_state()
                dial = session.dial()
                pos = session.position()
            lines = ["transport: %s" % transport.name]
            if len(ui) >= 6 and ui[0] == 0x73:
                lines.append(
                    "lights=0x%02x buttons=0x%02x progress=%d dial=%d"
                    % (ui[1], ui[2], ui[4], ui[5])
                )
            lines.append("dial: %s" % dial)
            lines.append(
                "position: %s" % ("(%.3f, %.3f) in" % pos if pos else "no reply")
            )
            return "\n".join(lines)

    def _t_preview_svg(self, args):
        from cricut_link.geometry import extract

        path = os.path.abspath(args["path"])
        if not os.path.exists(path):
            raise ValueError("file not found: %s" % path)
        svg = _load_svg(path)
        geom = extract(svg, area=args.get("area", "page"), order="optimize")
        if not geom.polylines:
            return "nothing to cut" + (
                "\n" + "\n".join(geom.warnings) if geom.warnings else ""
            )
        x0, y0, x1, y1 = geom.bbox
        out = [
            "%d objects, %d contours, %d points"
            % (geom.objects, len(geom.polylines), sum(len(p) for p in geom.polylines)),
            "page     %.2f x %.2f in" % (geom.page_w, geom.page_h),
            "artwork  x %.3f..%.3f  y %.3f..%.3f in" % (x0, x1, y0, y1),
            "size     %.3f x %.3f in" % (x1 - x0, y1 - y0),
            "mat 12x12: %s" % ("fits" if geom.fits("12x12") else "DOES NOT FIT"),
        ]
        out.extend(geom.warnings)
        return "\n".join(out)

    def _t_cut_svg(self, args):
        if not args.get("confirm"):
            return (
                "REFUSED: cut_svg requires confirm=true and an explicit "
                "pressure. The machine will also wait for its physical Go "
                "button before cutting."
            )
        from cricut_link.geometry import MAT_SIZES, extract

        path = os.path.abspath(args["path"])
        if not os.path.exists(path):
            raise ValueError("file not found: %s" % path)
        pressure = int(args["pressure"])
        if not 1 <= pressure <= 400:
            raise ValueError("pressure %d outside 1..400" % pressure)
        svg = _load_svg(path)
        geom = extract(svg, area=args.get("area", "page"), order="optimize")
        if not geom.polylines:
            return "nothing to cut"
        if not geom.fits("12x12"):
            return (
                "REFUSED: artwork %.3f x %.3f in does not fit the mat's "
                "usable area %s"
                % (
                    geom.bbox[2] - geom.bbox[0],
                    geom.bbox[3] - geom.bbox[1],
                    MAT_SIZES["12x12"],
                )
            )
        job = {
            "port": args.get("port", "auto"),
            "pressure": pressure,
            "offset": 0.25,
            "wait": bool(args.get("wait", True)),
            "park": True,
            "repeat": bool(args.get("repeat", False)),
            "unload": bool(args.get("unload", False)),
            "polylines": geom.polylines,
            "mat": "12x12",
            "summary": self._t_preview_svg({"path": path}),
        }
        self.jobs.summary = job["summary"]
        self.jobs.start(job, self.log)
        return (
            "job started (%d contours, pressure %d). The machine now waits "
            "for its physical Go button - poll job_state."
            % (len(geom.polylines), pressure)
        )

    def _t_job_state(self, args):
        return json.dumps(self.jobs.state(), indent=2)

    def _t_cancel_job(self, args):
        return "cancel requested" if self.jobs.cancel() else "no job running"


def _load_svg(path):
    _ensure_inkex()
    import inkex

    return inkex.load_svg(path).getroot()


def _ensure_inkex():
    try:
        import inkex  # noqa: F401

        return
    except ImportError:
        pass
    base = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    for cand in (
        os.path.join(base, "share", "inkscape", "extensions"),
        r"C:\Program Files\Inkscape\share\inkscape\extensions",
    ):
        if os.path.isdir(os.path.join(cand, "inkex")) and cand not in sys.path:
            sys.path.insert(0, cand)
            return


def main():
    server = InkCutterServer(log=lambda m: print(m, file=sys.stderr, flush=True))
    try:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                bad = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "parse error"},
                }
                sys.stdout.write(json.dumps(bad) + "\n")
                sys.stdout.flush()
                continue
            reply = server.handle(msg)
            if reply is not None:
                sys.stdout.write(json.dumps(reply) + "\n")
                sys.stdout.flush()
            if isinstance(msg, dict) and msg.get("method") == "exit":
                return 0
    finally:
        # never leave the daemon job thread mid-stream behind the exit
        server.jobs.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
