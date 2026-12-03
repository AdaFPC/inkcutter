"""Read-only probe for the Cricut link.

    python -m cricut_link.probe list
    python -m cricut_link.probe status    [--port COM4 | MAC]
    python -m cricut_link.probe handshake [--port COM4 | MAC]

``status`` only sends read-only queries. ``handshake`` adds the NewAES key
exchange. Neither commands motion.
"""

import argparse
import os
import sys

from .drivers import describe_ports, find_cricut_port, looks_like_mac, open_transport
from .wire import Session, kek_for_type


def fmt_hex(b, n=24):
    return " ".join("%02x" % x for x in b[:n]) + (" ..." if len(b) > n else "")


def _port(args):
    pref = args.port or "auto"
    if pref.upper().startswith("MAC:"):
        pref = pref[4:]                      # strip case-insensitively
    if looks_like_mac(pref):
        print("Transport: RFCOMM %s ch6" % pref)
    else:
        port = find_cricut_port(pref)
        if not port:
            raise SystemExit("no Cricut port found; pass --port (see `list`)")
        pref = port
        print("Port: %s @115200 8N1" % pref)
    return pref


def open_session(pref):
    kek = kek_for_type()                     # compute before opening: on a
    transport = open_transport(pref)         # bad machine type nothing leaks
    return transport, Session(transport, kek,
                              log=lambda m: print("  [log] " + m))


def cmd_list(_args):
    lines = describe_ports()
    if not lines:
        print("No active COM ports.")
        return
    print("Active COM ports:")
    for line in lines:
        print("  " + line)
    print("\nauto -> %s" % (find_cricut_port("auto") or "(none)"))


def cmd_status(args):
    pref = _port(args)
    transport, s = open_session(pref)
    with transport:
        st = s.machine_status()
        print("machine status   : %s" % (fmt_hex(st) or "(no reply)"))

        ui = s.interface_state()
        print("interface state  : %s" % (fmt_hex(ui) or "(no reply)"))
        if len(ui) >= 6 and ui[0] == 0x73:
            print("  lights=0x%02x buttons=0x%02x progress=%d dial=%d"
                  % (ui[1], ui[2], ui[4], ui[5]))

        d = s.dial()
        print("material dial    : %s" % ("no reply" if d is None else d))

        p = s.position()
        print("carriage position: %s"
              % ("no reply" if p is None else "(%.3f, %.3f) in" % p))


def cmd_handshake(args):
    pref = _port(args)
    transport, s = open_session(pref)
    with transport:
        print("KEK (derived)    : %s" % s.kek.hex())
        s.handshake()
        print("session key      : %s" % s.key.hex())
        body = s.send_enc(0xB9, b"", 800)
        print("encrypted 0xB9   : %s" % (fmt_hex(body) or "(no reply)"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list COM ports and flag a Cricut")

    for name, fn in (("status", cmd_status), ("handshake", cmd_handshake)):
        p = sub.add_parser(name)
        p.add_argument("--port", help="COM port, Bluetooth MAC, or 'auto'")
        p.set_defaults(func=fn)

    args = ap.parse_args(argv)
    if args.cmd == "list":
        cmd_list(args)
        return 0
    try:
        args.func(args)
    except Exception as exc:
        if os.environ.get("CRICUT_DEBUG"):
            raise                            # full traceback when diagnosing
        raise SystemExit("error: %s" % exc) from exc
    return 0


if __name__ == "__main__":
    sys.exit(main())
