# InkCutter (cricut-ink)

Cut SVG artwork from **Inkscape** directly on a **Cricut Explore Air 2**.
No Design Space, no account, no cloud, no subscription.

The page is the sheet: a point at (x, y) on the Inkscape page is cut at that
point on the mat. Nothing is re-cropped, re-centred or rescaled.

```
Inkscape (SVG) -> geometry -> polylines (inches) -> AES-256 session
               -> Bluetooth SPP / RFCOMM / USB CDC -> Explore Air 2
```

## Status

**Working on hardware.** Verified end-to-end on an Explore Air 2
(machine type 10, `HELIUM2`) over Bluetooth SPP and raw RFCOMM channel 6:

* NewAES key exchange, encrypted motion commands, plaintext queries
* A real 10 mm square cut, head parked at (4.0, 0.0) in
* The Design Space **button ritual** (see below), including pause, resume and
  eject-while-paused
* The Inkscape extension, installed and driving real cuts

Not yet verified: USB CDC (byte stream is identical; enumeration only), other
machine models, macOS/Linux.

## The button ritual

The driver replicates how Design Space behaves on the machine's two buttons:

| Situation | Behaviour |
| --- | --- |
| Job sent | Machine blinks **Load** until it sees the mat, then blinks **Go** |
| **Go** pressed | Cut starts |
| **Go** while cutting | Pause - the head stops within a couple of seconds |
| **Go** while paused | Resume |
| **Load/Eject** while paused | Abort and eject the mat |
| **Load/Eject** while cutting | Ignored, like Design Space |
| Cut finished | Machine blinks **Load/Eject** |
| **Go** after finishing | Repeats the same cut |
| **Load/Eject** after finishing | Ejects the mat |

Pause is flow control, not an opcode: the machine executes whatever is queued
and waits for more vectors. The driver streams 4-vector frames and refills
only when the machine's queue drains to ~2 vectors (the queue depth is
readable in the machine state), so a pause stops the head almost immediately
instead of coasting through tens of seconds of buffered motion.

## Architecture

Three layers, deliberately separated, plus a shared wire protocol:

```
plugin    inkscape/cricut_cut.*    SVG -> job dict (Inkscape 1.4 extension)
printer   cricut_link/printers/    machine behaviour: motion + ritual
driver    cricut_link/drivers/     byte transports: serial, Bluetooth RFCOMM
wire      cricut_link/wire.py      framing + AES session (shared)
```

* A driver only provides bytes (`write` / `read_reply` / `drain` / `close`).
* A printer consumes `CutJob` and returns `CutResult`.
* The plugin never touches transports or opcodes.

Adding a machine = a new `printers/` module (+ profile). Adding a transport =
a new `drivers/` module. Nothing else changes.

## Install

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_extension.ps1
```

Restart Inkscape; the extension appears under **Extensions > Cricut > Cricut Cut**.
Manual install: copy `inkscape\*.inx`, `inkscape\*.py` and the `cricut_link`
folder into `%APPDATA%\inkscape\extensions\cricut_cut\`.

New to this? **docs/setup.md** walks through pairing, the first cut, the
dial/material mapping and every failure message the tool can emit.

Requirements: Windows 10/11, Inkscape 1.2+ (developed on 1.4.3), a paired
Explore Air 2 or a USB cable. No Python packages - the tool runs on Inkscape's
bundled interpreter with stdlib only.

## Use

1. Design at 1:1; the printable area of a 12x12 mat is 11.5 x 11.5 in.
2. Select the paths to cut (or choose **Whole page**).
3. **Extensions > Cricut > Cricut Cut**; set pressure (157 = paper,
   272 = bonded fabric) and options.
4. Press **Apply**; the machine blinks **Load**, then **Go**; press **Go**.
5. Pause/resume with **Go**, eject with **Load/Eject** - same as Design Space.

Cut paths are centrelines: single-stroke lines for score/pen work, closed
outlines for cuts. Convert live text with **Path > Object to Path** first.
Use **Preview only** to check geometry, mat fit and offsets without touching
the machine - it also draws a locked **Cricut preview** layer on the canvas
(red cut paths in job order, blue dashed travel, grey mat rectangle). The
preview layer is never cut.

## Beyond Inkscape

* **Explorer context menu** - right-click any `.svg` for *Cricut: preview cut*
  or *Cricut: cut now*:
  `tools\install_context_menu.ps1` (pressure via `CRICUT_DEFAULT_PRESSURE`)
* **MCP server for agents** - OpenCode/Claude can list machines, preview SVGs
  and (confirm-gated) cut: `cricut_link/mcp_server.py`, stdlib-only JSON-RPC
  over stdio; config snippet in the module docstring
* **Weeding outlines** - offset outlines + weeding box for vinyl:
  `python -m cricut_link.weed drawing.svg`
* **Material presets** - the dial wheel maps to pressures in
  `cricut_link/presets/explore_air2.json`; edit to taste
* **Virtual Cricut** - a simulated machine for tests and demos:
  `--port virtual` works anywhere a port is accepted

## Command line

```powershell
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.probe list
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.probe status
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.probe handshake
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.testcut plan
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.testcut run --pattern comb
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.watch
```

`probe` is read-only (status, handshake). `diag` dumps raw frames. `watch`
prints every machine-state change - how the button bits were mapped.

## Repository layout

```
cricut_link/            the core (only geometry.py imports inkex)
  aes.py                pure-Python AES-256 ECB (FIPS-197 self-test)
  wire.py               framing, KEK, NewAES session
  drivers/              base.py, serial.py, rfcomm.py, virtual.py, discovery.py
  printers/             base.py (CutJob/CutResult), explore_air2.py
  geometry.py           SVG -> polylines
  preview.py            canvas toolpath preview layer
  weed.py               weeding outline generator
  materials.py          material presets loader (presets/*.json)
  locking.py            per-machine job lock (every spawn point)
  mcp_server.py         MCP stdio server for agents
  shell.py              Explorer context-menu entry point
  runner.py             job dict -> driver + printer
  probe.py diag.py watch.py testcut.py
inkscape/               the Inkscape extension (.inx + effect + job console)
tools/                  install scripts (extension, context menu)
presets/                material presets (see cricut_link/presets)
docs/protocol.md        the wire protocol, verified against hardware
tests/                  56 tests, no hardware needed (virtual Cricut)
```

## Roadmap

Tracked on GitHub - the epics are the map:

* [#1 - hardware verification](https://github.com/AdaFPC/inkcutter/issues/1):
  USB, done-state ritual, offset calibration, link hardening
* [#2 - Inkscape plugin to v1.0](https://github.com/AdaFPC/inkcutter/issues/2):
  in-UI progress/cancel, canvas preview, layer = operation, packaging
* [#3 - beyond Windows](https://github.com/AdaFPC/inkcutter/issues/3):
  Linux/macOS drivers, CI matrix
* [#4 - second tool holder](https://github.com/AdaFPC/inkcutter/issues/4):
  pen/score on tool B, tool matrix
* [#5 - gimmicks](https://github.com/AdaFPC/inkcutter/issues/5):
  pairing GUI, live cut visualization (CricutCam), phone companion, machine
  profiles, a virtual Cricut for tests

## Safety

The machine moves a blade. Keep hands clear of the carriage while a job runs.
Ctrl+C in the job console (or the abort button once the UI lands) sends the
abort opcode and clears the lights. Start with a scrap of paper.

## Credits

Protocol knowledge and the Explore Air 2 base buffer come from
[jpechart/opencutter](https://github.com/jpechart/opencutter) (MIT), which
documents and implements the same machine. See `NOTICE.md` for provenance and
interoperability notes.
