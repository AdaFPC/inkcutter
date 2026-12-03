"""Raw byte diagnostics over the link (read-only opcodes only).

    python -m cricut_link.diag [COM4 | MAC]

Prints the exact request/reply frames for the plaintext queries, which is the
fastest way to tell a transport problem from a protocol problem.
"""

import sys
import time

from .drivers import find_cricut_port, open_transport
from .wire import plain_frame


def main(port=None):
    pref = port or find_cricut_port("auto")
    if not pref:
        raise SystemExit("no Cricut port found; pass one explicitly")

    transport = open_transport(pref)
    with transport:
        print("transport %s" % transport.name)
        transport.drain()
        print("%-22s %s" % ("unsolicited on open",
                            transport.read_reply(600).hex(" ") or "(none)"))

        tests = [
            ("status 0x60", 0x60, b"\x00\x00\x00"),
            ("status 0x60 empty", 0x60, b""),
            ("interface 0x73", 0x73, b""),
            ("dial 0x38", 0x38, b"\x00\x00\x00"),
            ("position 0xB9", 0xB9, b""),
        ]
        for pass_no in (1, 2):
            print("--- pass %d ---" % pass_no)
            for label, op, payload in tests:
                transport.drain()
                req = plain_frame(op, payload)
                transport.write(req)
                time.sleep(0.15)
                raw = transport.read_reply(1200)
                print("%-18s req=%-16s raw=%s"
                      % (label, req.hex(" "), raw.hex(" ") if raw else "(none)"))
                time.sleep(0.3)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
