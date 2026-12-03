# Setup and troubleshooting

From "I own a Cricut" to the first cut. Windows first; Linux/macOS notes at
the end (the drivers exist but are newer).

## 1. Connect the machine

### Bluetooth (verified path)

1. Put the Explore Air 2 on, open Windows **Bluetooth & devices**, add a
   device; it appears as `CricutAIR2-XXXX` (the suffix is the MAC tail).
   No PIN is expected.
2. Windows creates a **Standard Serial over Bluetooth link (COMx)** port.
   This port is a *phantom*: it does not fully exist until an RFCOMM link is
   up. InkCutter sidesteps it - the Bluetooth driver opens a raw RFCOMM
   socket (channel 6) straight to the machine, so you never need to touch
   the COM port.
3. Nothing else to configure. `python -m cricut_link.probe list` should show
   the port flagged `<-- Cricut>`.

### USB

The Explore Air 2 is a driver-less USB CDC serial device (vendor id
`0x20D3`). Plug it in; Device Manager shows a COM port under "Ports (COM &
LPT)". USB verification is tracked in issue #6 - Bluetooth is the
battle-tested path today.

## 2. Install the extension

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_extension.ps1
```

Restart Inkscape. The extension is under **Extensions > Cricut > Cricut Cut**.

Manual install: copy `inkscape\*.inx`, `inkscape\*.py` and the whole
`cricut_link` folder into `%APPDATA%\inkscape\extensions\cricut_cut\`.

Optional extras:

```powershell
# right-click an .svg in Explorer: preview / cut
powershell -ExecutionPolicy Bypass -File tools\install_context_menu.ps1
```

## 3. First cut

1. Fine-point blade seated in holder **A** (arrow down, firmly).
2. Scrap paper stuck to the mat; mat inserted until the machine grips it.
3. In Inkscape: page sized like your mat (11.5 x 11.5 in usable for a
   12 x 12 mat), draw a small square, select it.
4. **Extensions > Cricut > Cricut Cut**: pressure 157 (paper), Preview first.
5. Apply. A small job window appears (or use the Debug console option).
   The machine blinks **Load** until it sees the mat, then blinks **Go**.
6. Press **Go** on the machine. Pause with **Go**, eject with **Load/Eject** -
   same ritual as Design Space. See the README's ritual table.

The job window shows progress and has Pause / Resume / Abort. Pause is
flow control: the head stops within a couple of seconds, wherever it is -
resuming continues exactly where it stopped.

## 4. Materials and the dial

The machine's dial position is readable and maps to pressures (see
`cricut_link/presets/explore_air2.json`): paper 157, vinyl 180, cardstock
249, bonded fabric 272. Set the pressure in the dialog to match the dial and
your material. To add your own material, copy a preset file and edit -
validation rejects typos loudly (pressure must be 1..400).

## Troubleshooting

**"no Cricut found" / no port flagged**
- Machine on? Within range? Paired in Windows?
- `python -m cricut_link.probe list` - is any port flagged `<-- Cricut>`?
- If the paired machine is listed but the port is not: the phantom port is
  normal; the driver should fall back to RFCOMM by MAC. Check that the
  paired device is discoverable (`Get-PnpDevice -PresentOnly | ? FriendlyName -like 'Cricut*'`).

**"cannot open COMx (error 5)"**
- Something else owns the port: another Inkscape job, the CLI, the MCP
  server. InkCutter locks the machine per-job; the busy message names the
  holder (pid + how long).
- A stale lock from a crashed job is broken automatically after the owner
  PID dies (or 2 h); to force it, delete
  `%TEMP%\cricut_ink\locks\<key>.lock`.

**"NewAES handshake did not complete"**
- Power-cycle the machine and retry (the handshake retries 3x itself).
- Happens right after another tool used the machine: give it 2 s and retry.
- Persistent failure on a *different* Cricut model: only the Explore Air 2
  key is present (machine type 10).

**The machine blinks Load but never sees the mat**
- Mat not inserted far enough (roller must grip it), or the mat sensor is
  blocked. The Load light blinking is the prompt; a solid/other pattern
  means it is busy.

**Cut lands offset from the drawing**
- Check the preview layer: it shows exactly what will be cut and where.
- The page origin maps to the mat grid's top-left corner (0.25 in margin,
  configurable as *Mat offset*).
- Systematic offset on every job: measure and adjust the offset (calibration
  procedure in issue #8).
- Artwork bigger than the printable area is refused by preview (red flag in
  the summary).

**Live text was skipped**
- Convert text: **Path > Object to Path**, then re-run. The preview warns
  about it.

**The cut pauses for a second or two after I press Go**
- Expected: the machine finishes the ~4 queued moves (about a second), then
  stops and the Go light blinks. Go resumes.

**Errors in the job window**
- The window shows the last log line and the error in red; the same text is
  in `%TEMP%\cricut_ink\*.status.json`. The Debug console option prints the
  full log.

## Linux / macOS

The core and the virtual machine run anywhere Python does, and the unit
suite runs on Windows, Linux and macOS in CI. Driver reality:

- **USB serial**: the Windows ctypes driver is the battle-tested path.
  A POSIX termios driver (`cricut_link/drivers/posix_serial.py`) is in
  main and covered by CI, but has never driven real hardware (#17).
- **Bluetooth**: raw RFCOMM (channel 6) is Windows-only. On Linux and
  macOS plug in USB, or bind your OS's own SPP serial port and pass it
  as `--port`. Tracking: #18.

Windows remains the verified reference until hardware checks land for
the others; the virtual machine (`--port virtual`) works everywhere.

## Safety

The machine moves a blade. Hands clear of the carriage whenever a job is
loaded. Abort (window button or Ctrl+C in the console) sends the abort
opcode and clears the lights, but the carriage may take a moment to stop.
Keep the blade object free of debris; a stuck blade cuts deep in one spot.
