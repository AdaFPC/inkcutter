"""First-motion test: cut one square.

    python -m cricut_link.testcut plan
    python -m cricut_link.testcut run --port auto --x 1 --y 1 --size 0.4 --pressure 157

Load a mat with scrap paper and a blade before running. The machine blinks
Load until it sees the mat, then blinks Go; press the physical Go button.
While cutting, Go pauses and Load/Eject ejects (same ritual as Design Space);
afterwards Go repeats and Load/Eject unloads.
"""

import argparse
import sys
import time

from .drivers import find_cricut_port, open_transport
from .printers import CutJob, Cancelled, ExploreAir2, Unloaded
from .wire import Session


def square(x, y, size):
    return [[(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]]


def cmd_plan(args):
    machine = square(args.x + args.offset, args.y + args.offset, args.size)
    print("one closed square, %.3f in per side" % args.size)
    print("page inches  (%.3f, %.3f) .. (%.3f, %.3f)"
          % (args.x, args.y, args.x + args.size, args.y + args.size))
    print("machine inches (offset %.3f):" % args.offset)
    for p in machine[0]:
        print("  (%.3f, %.3f)" % p)
    print("sequence: handshake -> mat -> Go -> setup -> 1 frame -> park")
    print("plan mode sends nothing")
    return 0


def cmd_run(args):
    pref = find_cricut_port(args.port) if not _is_mac(args.port) else args.port
    if not pref:
        raise SystemExit("no Cricut found; pass --port (see `python -m cricut_link.probe list`)")

    machine = square(args.x + args.offset, args.y + args.offset, args.size)
    t0 = time.time()
    transport = open_transport(pref)
    with transport:
        print("[%6.2fs] driver: %s" % (time.time() - t0, transport.name))
        session = Session(transport)
        printer = ExploreAir2(session,
                              log=lambda m: print("[%6.2fs] %s" % (time.time() - t0, m)))
        job = CutJob(
            polylines=machine,
            pressure=args.pressure,
            wait_mat=not args.manual,
            wait_go=not args.manual,
            repeat=args.repeat,
            unload=args.unload,
        )
        try:
            result = printer.execute(job)
            print("[%6.2fs] DONE - %s" % (time.time() - t0, result))
        except (Unloaded, Cancelled, KeyboardInterrupt) as exc:
            print("\nstopped (%s)" % exc)
            printer.abort_and_lights_off()
            return 130
        except Exception as exc:
            print("ERROR: %s" % exc)
            printer.abort_and_lights_off()
            return 1
    return 0


def _is_mac(text):
    from .drivers.discovery import looks_like_mac
    text = (text or "").replace("MAC:", "")
    return bool(text) and text.lower() != "auto" and looks_like_mac(text)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--port", default="auto")
        p.add_argument("--x", type=float, default=1.0, help="page inches")
        p.add_argument("--y", type=float, default=1.0, help="page inches")
        p.add_argument("--size", type=float, default=0.4, help="side, inches")
        p.add_argument("--offset", type=float, default=0.25, help="mat offset, inches")
        p.add_argument("--pressure", type=int, default=157)

    common(sub.add_parser("plan"))
    run = sub.add_parser("run")
    common(run)
    run.add_argument("--manual", action="store_true", help="do not wait for mat/Go")
    run.add_argument("--repeat", action="store_true",
                     help="blink Load/Eject when done; Go repeats, Load unloads")
    run.add_argument("--unload", action="store_true", help="eject the mat when done")

    args = ap.parse_args(argv)
    return cmd_plan(args) if args.cmd == "plan" else cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
