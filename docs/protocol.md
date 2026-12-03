# Cricut Explore Air 2 — wire protocol

Everything this project implements, with evidence labels: **[V]** verified on
hardware, **[I]** inferred (captures of Design Space / static analysis), **[H]**
hypothesis (test it before trusting it).

Reference implementation: `cricut_link/wire.py` (framing + session) and
`cricut_link/printers/explore_air2.py` (motion + ritual). A reader should be
able to build a second client from this document alone.

## 1. Transports [V]

The byte stream is identical over:

| Transport | Addressing | Notes |
| --- | --- | --- |
| USB CDC | COM port, VID `0x20D3`, 115200 8N1 | enumeration verified; cut-over-USB still to be exercised (#6) |
| Bluetooth Classic SPP | Windows outgoing COM port | the port is a *phantom* until the link is up |
| Bluetooth Classic RFCOMM | raw `AF_BTH` socket, **channel 6** | verified live: first-try success |

Bluetooth identity comes from the PnP instance id:
`BTHENUM\{00001101-...}_VID&00010039_PID&5056\...DEV_<MAC>`.
The Explore Air 2 has no BLE GATT surface for this protocol [V - no BLE
services beyond the standard ones were observed while pairing].

## 2. Framing

**Plaintext** (status, dial, lights, buttons, load/unload, abort) — [V]

```
[len] [op] [payload...]        len = 1 + len(payload), counts op + payload
                               NO checksum
```

Example — read the dial (`04 38 00 00 00`), reply `02 38 0b` (dial = 11):
the reply's first byte is its own body length, then the op echo.

**Encrypted** (motion and everything in a cut session) — [V]

```
[0x80 | encLen] [ AES-256-ECB(inner) ]
inner = [len] [op] [payload] zero-padded to the next 16-byte multiple,
        8-bit sum checksum of (len+op+payload) in the LAST byte of the block
```

`encLen` is the encrypted byte count; 128 wraps to `0x00`, so the header
reads `0x80` [V]. A 13-vector MultiDraw frame is 119 bytes of core → pads to
one 128-byte block.

**Replies** — [V]

```
[hdr] [body]        hdr = body length; hdr & 0x80 => body is encrypted
```

The machine byte-stuffs its replies: `0x24` → `0x5E 0xA2` (the client
un-stuffs). Whether literal `0x5E` is escaped too is unobserved [I: the
client only un-stuffs the pair, and no reply in our captures contained a
bare `0x5E`].

## 3. Key exchange (NewAES) — [V]

```
host -> 0x60 machine status          (resyncs the machine's frame parser)
host -> 0xCF RESET_AES  [3 random bytes]
host -> 0xC7 NEWAES     [slot byte=7] + [47 random bytes]
machine -> 0x30 marker + 48 bytes encrypted under the per-type KEK
```

The 48 bytes decrypt to `[0x01][32-byte session key][15 more]`. `plain[0]
== 0x01` is the acceptance test for the whole KEK derivation.

KEK derivation from the 64-byte per-machine-type base buffer [V live,
buffer itself from OpenCutter]:

```
KEK[i] = base[63 - 2*i]        i = 0..31
```

Explore Air 2 base buffer (machine type 10):

```
204c63cd413760ad33e2142121165655728372dd44c351db15947136336078aa
21d913388505788b568a3787112c2500011e64e570b231cb56c9868605401618
```

Derived KEK: `184086c9cbb2e51e002c878a8b0538d9aa603694dbc3dd83551621e2ad37cd4c`.
Override with `CRICUT_BASE_BUFFER_HELIUM2`. Session keys rotate per handshake
(observed keys differ on every connect) [V].

## 4. Opcodes

| Op | Name | Direction | Session | Evidence |
| --- | --- | --- | --- | --- |
| `0x60` | machine status | query | no | [V] `09 60 6a 00 ...` (firmware `0x6a`) |
| `0x73` | interface state | query | no | [V] see §5 |
| `0x38` | material dial | query | no | [V] `38 [stop]` |
| `0x72` | set lights | command | no | [V] two payload bytes; effects partly decoded |
| `0x71` | clear buttons | command | no | [V] payload `0f` clears press latches |
| `0x84` | unload mat | command | no | [V] |
| `0x68` | abort | command | no | [V] empties the vector queue |
| `0xB9` | carriage position | query | either | [V] `b9 [x f32 BE] [y f32 BE]` inches |
| `0xC7` / `0xCF` | NewAES / reset | exchange | no | [V] §3 |
| `0x21` | BeginDraw | command | yes | [V] observed in captures |
| `0x22` | EndDraw | command | yes | [V] |
| `0x30` | SetMachineState | command | yes | [I] payload: pressure (+ tool? see #23) |
| `0x31` | geometry constants | command | yes | [I] `P31` copied from captures |
| `0xA1` | speed register x4 | command | yes | [I] semantics unknown — #43 |
| `0x76` | OrientBlade | command | yes | [I] `00 00 00 3e 00 00 00 80` |
| `0x43` | MultiDrawVector | stream | yes | [V] §6 |

Not yet explored: the remaining commands the native bridge registers
(tool selection, print-then-cut, sensor) — tracked in #23, #32.

## 5. Machine state (`0x73`)

`73 [lights] [buttons] 03 [progress] [dial]` — [V]

| Byte | Meaning |
| --- | --- |
| lights | bit `0x10` = mat loaded; LED patterns are host-driven via `0x72` |
| buttons | `0x02` Go/Pause pressed, `0x04` Load/Eject pressed — latched, cleared by `0x71`; both verified live |
| progress | **queued vector count** — rises with each accepted vector, drains while cutting, hits 0 when empty [V] |
| dial | 1..16; 11 = Cardstock, 13 = Bonded Fabric |

The progress byte is the flow-control signal: it told us why "pause" looked
broken (a deep queue keeps cutting) and gave us the pacing rule in §6.

## 6. Flow control and the cut sequence — [V]

```
0x22 EndDraw
0x30 pressure           28 00 00 0d 0c 03 e8 03 e8 00 [p_hi] [p_lo]
0x31 P31                40000000 3ecccccd 40000000 3ecccccd
                        40400000 421a6666 40400000 421a6666
0xA1 x4                 0061 0000012c / 0086 0000012c
                        005e 00000096 / 0083 00000096
0x21 BeginDraw
0x22 EndDraw
0x76 OrientBlade        00 00 00 3e 00 00 00 80
0x21 BeginDraw
0x43 ...                vector frames
0x22 EndDraw
0x21 BeginDraw          park: 2 pen-up moves to (4.0, 0.0)
0x43 ...
0x22 EndDraw
```

Vector entries are 9 bytes `[type][x f32 LE][y f32 LE]`: type 2 = pen-up move
(contour start), type 0 = pen-down line. Machine inches, top-left origin,
Y down; the mat's 0.25 in margin means page coordinates get +0.25 [V live,
offset measured only roughly — #8].

**Queue behaviour** [V]: `0x43` replies (decrypted) are
`[05][status][op][84][01][fifo_free]...` — status `0x01` = frame DROPPED
(queue full), `fifo_free` = free slots. The machine executes queued vectors
at its own pace (~1.3–1.5 one-inch vectors/s at bonded-fabric speeds); a
host that streams 13-vector frames back-to-back fills the queue to ~150
vectors, so a pause that only stops the host lets the head coast for tens of
seconds.

**Pacing rule** (what Design Space must do): stream small frames (4 vectors)
and refill only when `progress` drains to ~2. A Go press then stops the head
in ~2 s. Pause/resume/eject are then exactly the ritual in the README.

## 7. The button ritual — [V]

| Situation | Behaviour |
| --- | --- |
| job sent | blink Load until mat, then blink Go |
| Go | cut starts |
| Go while cutting | pause (queue starves) |
| Go while paused | resume |
| Load/Eject while paused | abort + eject |
| Load/Eject while cutting | ignored |
| cut finished | blink Load/Eject |
| Go after finish | repeat the same cut |
| Load/Eject after finish | eject |

Repeat = re-handshake + re-send the same geometry [V for the mechanism; the
done-state branches are exercised in tests and pending a hardware pass, #7].

## 8. Pressure — [I]

`0x30` carries a 16-bit pressure. Presets (OpenCutter, consistent with live
cuts at dial 11/13): paper 157 (Less 149 / More 165), vinyl 180, iron-on 203,
light cardstock 226, cardstock 249, bonded fabric 272, poster board 295.
Dial stop → pressure mapping ships in `cricut_link/presets/`.

## 9. How this was recovered (methodology)

1. **Static analysis** of the installed Design Space application: the
   Electron `app.asar` (machine records, bridge protobuf, orchestration) and
   the native bridge `device-common/CricutDevice.exe` — strings and code
   paths named the protocol pieces (`INewAES`, `IResetAES`,
   `ZorroNewAESCommand`, `usb_serial_transport`, `bluetooth_serial_transport`).
2. **Prior art**: jpechart/opencutter documents the same machine; used as a
   hypothesis, then verified claim by claim.
3. **Live capture**: read-only probes first (`0x60/0x73/0x38/0xB9`), raw
   frame dumps, then the handshake, then motion — one unknown at a time, with
   the machine state observed after each step.
4. **Differential tests**: dial turned by hand (state byte changed), buttons
   pressed during a run (raw `0x73` logging), long cuts (queue drain
   observed), all while logging frames.

The full session log lives in the local `.docs/` folder (git-ignored);
distilled findings belong here.

## 10. Open questions

- `0xA1` speed registers: what each of the four controls (#43)
- `0x60` status bytes beyond firmware (#42)
- Tool B selection and pen pressure (#23)
- Print-then-cut: sensor scan flow, opcodes, mark geometry (#32)
- Whether the machine itself enforces PtC printable bounds (#35 gate)
- Multi-pass: host-side re-stream vs an opcode (#44)
- Byte-stuffing of literal `0x5E` in replies (§2)
