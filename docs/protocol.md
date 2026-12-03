# Explore Air 2 link protocol

What this project implements, recovered from Cricut Design Space's native
bridge (`device-common/CricutDevice.exe`) and verified against a live
Explore Air 2 (machine type 10, `HELIUM2`, Bluetooth name `CricutAIR2`).

The byte stream is identical over USB CDC (VID `0x20D3`, 115200 8N1) and
Bluetooth Classic SPP/RFCOMM (channel 6). Windows exposes the paired machine
as a "Standard Serial over Bluetooth link" COM port.

## Framing

```
plaintext   [len] [op] [payload...]            len = 1 + len(payload), no checksum
encrypted   [0x80|encLen] [ AES-256-ECB(inner) ]
inner       [len] [op] [payload] zero padding, checksum of (len+op+payload)
            in the last byte of the padded block
```

`encLen` is the encrypted byte count (16, 32, ...); 128 wraps to `0x00`, so the
header reads `0x80`.

Replies are `[hdr][body]`. `hdr & 0x80` means the body is encrypted. The byte
pair `0x5E 0xA2` un-stuffs to a literal `0x24`; this applies to replies only
(outgoing frames are not stuffed).

## Key exchange (`NewAES`)

1. Optional `0x60` status to resync the frame parser.
2. `0xCF` (`RESET_AES`) with 3 random bytes.
3. `0xC7` (`NEWAES`) with 48 bytes: `[slot] + 47 random`. Design Space uses
   slot 7.
4. The machine answers with 48 encrypted bytes, then a `0x30` marker.
5. Decrypt those 48 bytes with AES-256-ECB under the per-type KEK.
   `plain[0] == 0x01`; `plain[1:33]` is the AES-256 session key.

KEK derivation from the 64-byte per-machine-type base buffer:

```
KEK[i] = base[63 - 2*i]        i = 0..31
```

Explore Air 2 base (published by OpenCutter, MIT):

```
204c63cd413760ad33e2142121165655728372dd44c351db15947136336078aa
21d913388505788b568a3787112c2500011e64e570b231cb56c9868605401618
```

The derived KEK is
`184086c9cbb2e51e002c878a8b0538d9aa603694dbc3dd83551621e2ad37cd4c`.
Override with `CRICUT_BASE_BUFFER_HELIUM2` (128 hex chars) to use your own.

## Opcodes used

| Op | Meaning | Session? |
| --- | --- | --- |
| `0x60` | machine status | no |
| `0x73` | interface state | no |
| `0x38` | material dial | no |
| `0x72` | set lights | no |
| `0x71` | clear buttons | no |
| `0x84` | unload mat | no |
| `0x68` | abort | no |
| `0xB9` | carriage position | either |
| `0xC7` | NewAES handshake | no |
| `0xCF` | reset AES | no |
| `0x21` | BeginDraw | yes |
| `0x22` | EndDraw | yes |
| `0x30` | SetMachineState (pressure) | yes |
| `0x31` | geometry constants (P31) | yes |
| `0xA1` | speed register | yes |
| `0x76` | OrientBlade | yes |
| `0x43` | MultiDrawVector | yes |

### Status / interface / dial

`0x60` with `00 00 00` returns
`09 60 6a 00 00 00 00 00 00 00` (firmware byte `0x6a`).

`0x73` returns `73 [lights] [buttons] 03 [progress] [dial]`:

| Byte | Meaning |
| --- | --- |
| `lights` | bit `0x10` = mat loaded; the plugin drives LEDs with `0x72` |
| `buttons` | bit `0x02` = Go/Pause pressed, bit `0x04` = Load/Eject pressed (both latched, cleared by `0x71`; both verified live) |
| `progress` | **queued vector count**: increases with each accepted vector, drains steadily while the machine cuts; reaches 0 when the queue is empty |
| `dial` | material dial stop (11 = Cardstock, 13 = Bonded Fabric, ...) |

### Button ritual (same as Design Space, verified live)

```
send            -> blink Load until mat, then blink Go
Go              -> cut starts
Go while cutting -> pause (the move queue starves and the machine stops)
Go while paused  -> resume
Load while paused-> abort + eject the mat
Load while cutting -> ignored
cut finished    -> blink Load/Eject; Go repeats the same cut,
                   Load/Eject ejects the mat
```

Pause is pure flow control: the machine executes its queued vectors and waits
for more, so the host pauses by not streaming and resumes by continuing.
Latency equals the queued motion, which is why the host must keep the queue
nearly empty - stream small `0x43` frames and refill only when `progress`
drops to ~2 vectors. A deep queue keeps cutting for tens of seconds after the
pause press.

`0x38` with `00 00 00` returns `38 [dial]`. Dial stops map to materials
(11 = Cardstock, 13 = Bonded Fabric, ...).

`0xB9` returns `b9 [x f32 BE] [y f32 BE]` in inches; idle park is about
`(4.06, 0.00)`.

## Cut sequence

```
0x22 EndDraw
0x30 pressure        payload 28 00 00 0d 0c 03 e8 03 e8 00 [p_hi] [p_lo]
0x31 P31             geometry constants
0xA1 x4              speed registers
0x21 BeginDraw
0x22 EndDraw
0x76 OrientBlade     00 00 00 3e 00 00 00 80
0x21 BeginDraw
0x43 ...             vector frames
0x22 EndDraw
0x21 BeginDraw       park
0x43 2 pen-up moves to (4.0, 0.0)
0x22 EndDraw
```

`P31`:

```
40000000 3ecccccd 40000000 3ecccccd 40400000 421a6666 40400000 421a6666
```

Speed registers:

```
00 61 00 00 01 2c
00 86 00 00 01 2c
00 5e 00 00 00 96
00 83 00 00 00 96
```

Vector frame payload: up to 13 entries of 9 bytes,
`[type][x f32 LE][y f32 LE]`. Type 2 = pen-up move to a contour start,
type 0 = pen-down line. 13 entries + 2-byte header = 119 bytes, which pads to
one 128-byte encrypted block.

A dropped frame replies with `body[1] == 0x01`; `body[5]` carries the free FIFO
slots. Retry after a short wait.

## Coordinates

Machine inches, top-left origin, Y down. Cricut mats have a 0.25 in printable
margin: the page origin maps to the grid corner, so page coordinates get
`+0.25` on both axes. Usable page area is 11.5 x 11.5 in for a 12x12 mat.

## Pressure

`0x30` carries a 16-bit pressure value. Measured presets: paper 157
(Less 149 / More 165), vinyl 180, cardstock 249, bonded fabric 272, poster
board 295. The dial position is live-readable via `0x38`, so the plugin can
match what the user selected.

## Transport notes

* USB: USB CDC serial. The vendor ID is `0x20D3` (not yet exercised on
  hardware; the stream is byte-identical).
* Bluetooth: Classic SPP on RFCOMM channel 6. The Windows outgoing COM port is
  a phantom until the link is up, so `cricut_link.drivers.rfcomm` opens a raw
  `AF_BTH` socket to the MAC on channel 6 — verified live: status, interface,
  dial and position all answer over that socket.
* Bluetooth identity comes from the PnP instance id,
  `BTHENUM\...VID&00010039_PID&5056...DEV_<MAC>`.
