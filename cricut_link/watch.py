"""Watch the machine's interface state and print changes.

    python -m cricut_link.watch [COM4 | MAC]

Polls 0x73 continuously and prints a line whenever anything changes. Use it to
learn what the Load/Eject and Go/Pause buttons report: run this, press a
button, read the bit.
"""

import sys
import time

from .drivers import find_cricut_port, open_transport
from .wire import Session

LIGHT_MAT = 0x10
BUTTON_GO = 0x02
BUTTON_LOAD = 0x08


def decode(body):
    if len(body) < 6 or body[0] != 0x73:
        return ""
    lights, buttons, progress, dial = body[1], body[2], body[4], body[5]
    bits = []
    if lights & LIGHT_MAT:
        bits.append("mat")
    if buttons & BUTTON_GO:
        bits.append("GO")
    if buttons & BUTTON_LOAD:
        bits.append("LOAD")
    return ("lights=%02x buttons=%02x [%s] progress=%d dial=%d"
            % (lights, buttons, " ".join(bits) or "-", progress, dial))


def main(port=None, interval=0.1):
    pref = port or find_cricut_port("auto")
    if not pref:
        raise SystemExit("no Cricut found; pass a port or MAC")
    transport = open_transport(pref)
    try:
        print("watching %s - press Ctrl+C to stop" % transport.name)
        session = Session(transport)
        last = None
        while True:
            try:
                body = session.interface_state()
            except Exception as exc:
                print("link error: %s" % exc)
                time.sleep(1.0)
                continue
            if body != last:
                print(time.strftime("%H:%M:%S"), body.hex(" "), decode(body), flush=True)
                last = body
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nbye")
        return 0
    finally:
        transport.close()          # every exit path releases the port


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
