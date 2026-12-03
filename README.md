# Cricut Ink

Cut SVG artwork from **Inkscape** directly on a **Cricut Explore Air 2**.
No Design Space, no account, no cloud, no subscription.

The page is the sheet: a point at (x, y) on the Inkscape page is cut at that
point on the mat. Nothing is re-cropped, re-centred or rescaled.

```
Inkscape (SVG)  ->  cricut_link.geometry  ->  polylines (inches)
                ->  AES-256 session       ->  Bluetooth SPP / USB CDC
                ->  Explore Air 2
```

## Status

Verified end-to-end on a **Cricut Explore Air 2** (machine type 10, `HELIUM2`):

* Bluetooth Classic SPP (Windows "Standard Serial over Bluetooth link" COM port)
* AES key exchange, encrypted commands, a real 10 mm test square, and the
  end-of-job park at (4.0, 0.0) in
* Inkscape 1.4 extension, SVG -> toolpath -> machine

Not yet verified:

* USB CDC (same byte stream; enumeration only)
* raw RFCOMM-by-MAC fallback for when the Windows COM port is a phantom
* other Cricut models (only the Explore Air 2 key is present)

## Requirements

* Windows 10/11
* Inkscape 1.2+ (developed against 1.4.3)
* A paired Cricut Explore Air 2 (Bluetooth) or USB cable
* No Python packages to install: the link uses Inkscape's bundled Python plus
  `ctypes` and a small pure-Python AES

## Install

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_extension.ps1
```

Restart Inkscape. The extension appears under **Extensions > Cricut > Cricut Cut**.

Manual install: copy `inkscape\*.inx`, `inkscape\*.py` and the `cricut_link`
folder into `%APPDATA%\inkscape\extensions\cricut_cut\`.

## Use

1. Design at 1:1 on a page the size of your mat's printable area
   (11.5 x 11.5 in for a 12 x 12 mat).
2. Select the paths to cut (or choose **Whole page**).
3. **Extensions > Cricut > Cricut Cut**.
4. Set pressure (157 = paper, 272 = bonded fabric), mat size, and whether to
   eject the mat afterwards.
5. Press **Apply**. A console window opens; the machine blinks **Load** until it
   sees the mat, then blinks **Go**. Press the physical Go button.

Use **Preview only** to check the bounding box and mat fit without touching the
machine.

Cut paths are treated as centrelines: draw single-stroke lines for score/pen
work, and closed outlines for cuts. Convert live text with
**Path > Object to Path** first.

## Positioning

* Coordinates are machine inches, top-left origin, Y down - the same sense as
  the SVG page.
* The mat's printable grid starts 0.25 in in from the physical corner, so the
  plugin adds `offset` (default 0.25) to page coordinates. Page (0, 0) maps to
  the grid's top-left corner.
* `Mat` is used for a fit check only: 12x12 -> 11.5 x 11.5 in usable,
  12x24 -> 11.5 x 23.5 in.

If your cuts land consistently offset, measure the error and adjust **Mat
offset** rather than moving the artwork.

## Safety

The machine moves a blade. Keep hands clear of the carriage while a job runs.
Press Ctrl+C in the job console to abort (the tool sends the abort opcode and
clears the lights). Start with a scrap of paper and the blade seated correctly.

## Protocol in one screen

| Piece | Shape |
| --- | --- |
| Plaintext frame | `[len][op][payload]`, `len` = bytes after `len`, no checksum |
| Encrypted frame | `[0x80\|encLen][AES-256-ECB(inner)]` |
| Encrypted inner | `[len][op][payload]`, zero-padded to 16 bytes, sum checksum in the block's last byte |
| Reply | `[hdr][body]`; `hdr & 0x80` = encrypted; `0x5E 0xA2` un-stuffs to `0x24` |
| Handshake | `0xCF` reset, then `0xC7` + 48 random bytes; reply decrypts under the KEK, starts `0x01`, next 32 bytes = session key |
| KEK | `KEK[i] = base[63 - 2i]` over the 64-byte per-machine-type base |
| Motion | `0x22` EndDraw, `0x30` pressure, `0x31` geometry, `0xA1` speeds, `0x21` BeginDraw, `0x76` OrientBlade, `0x43` vectors, park |

Vector entries are 9 bytes: `[type][x f32 LE][y f32 LE]`, type 2 = pen-up move
(first point of a contour), type 0 = pen-down line. At most 13 vectors per
`0x43` frame (119 bytes -> one 128-byte block).

See `docs/protocol.md` for the longer version.

## The machine ritual

The driver replicates how Design Space behaves on the machine's two buttons:

| Situation | Behaviour |
| --- | --- |
| Job sent | Machine blinks **Load** until it sees the mat, then blinks **Go** |
| **Go** pressed | Cut starts |
| **Go** while cutting | Pause (the move buffer starves and the machine stops) |
| **Go** while paused | Resume |
| **Load/Eject** while paused | Abort and eject the mat |
| **Load/Eject** while cutting | Ignored, like Design Space |
| Cut finished | Machine blinks **Load/Eject** |
| **Go** after finishing | Repeats the same cut |
| **Load/Eject** after finishing | Ejects the mat |

Pause is honest flow control: the machine executes what is already in its FIFO
and waits for more vectors, so stopping the stream pauses it and continuing
resumes it. Use the "When done, blink Load/Eject" option to keep the
repeat/unload wait, or uncheck it (and/or "Eject mat when done") for a
fire-and-forget cut.

## Architecture

Three layers, deliberately separated:

```
plugin    inkscape/cricut_cut.py    SVG -> job dict; Inkscape UI
printer   cricut_link/printers/     machine behaviour: motion + button ritual
driver    cricut_link/drivers/      byte transports: serial, Bluetooth RFCOMM
```

with the shared `cricut_link/wire.py` (framing + AES session) between driver
and printer. Adding a second machine means adding a `printers/` module;
adding a transport means adding a `drivers/` module. Nothing else changes.

## Repository layout

```
cricut_link/        the core (no Inkscape imports outside geometry.py)
  aes.py            pure-Python AES-256 ECB (FIPS-197 self-test)
  wire.py           framing, KEK, NewAES session (transport-agnostic)
  drivers/
    base.py         Transport interface
    serial.py       Win32 COM port via ctypes (no pyserial)
    rfcomm.py       raw RFCOMM socket (AF_BTH, channel 6)
    discovery.py    find the Cricut COM port / Bluetooth MAC
  printers/
    base.py         CutJob / CutResult / Printer interface
    explore_air2.py Explore Air 2: motion sequence + button ritual
  geometry.py       SVG -> polylines (uses Inkscape's inkex)
  runner.py         job dict -> driver + printer
  probe.py          read-only status / handshake CLI
  diag.py           raw frame dump
  watch.py          live interface-state monitor (learn the button bits)
  testcut.py        first-motion square test
inkscape/           the Inkscape extension (.inx + effect + job console)
tools/              install script
docs/               tracked protocol notes
.docs/              local session logs (git-ignored)
```

## Command line

```powershell
python -m cricut_link.probe list
python -m cricut_link.probe status
python -m cricut_link.probe handshake
python -m cricut_link.testcut plan
python -m cricut_link.testcut run --pressure 157
```

Use Inkscape's Python if the system one lacks `inkex`:

```powershell
& "C:\Program Files\Inkscape\bin\python.exe" -m cricut_link.probe status
```

## Credits

Protocol knowledge and the Explore Air 2 base buffer come from
[jpechart/opencutter](https://github.com/jpechart/opencutter) (MIT), which
documents and implements the same machine. See `NOTICE.md` for provenance and
interoperability notes.
