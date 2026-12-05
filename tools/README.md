# Tools

Desktop helpers for developing and debugging without the full chain. `server.py` and `led_tester.py` need only Python 3 (standard library; `server.py` uses tkinter).

## `capture_exports.py` — inspect native capture exports

For `CaptureError failure=symbols`, inspect copies of the TV's native libraries before
adding aliases to `Capture.cs`. This tool reads ELF files locally; it never loads a library
or invokes its functions. Works on macOS, Linux and Windows with Python 3 and `pyelftools`:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install pyelftools
.venv/bin/python tools/capture_exports.py /path/to/libvideoenhance.so > capture-exports.json
```

On Windows, use `.venv\\Scripts\\python.exe`. Multiple local library paths may be passed.
The JSON records file hashes, architecture, dependencies, defined dynamic exports with
`rgb`, `measure` or `capture` in their names, and the nine aliases currently tried by the
service. Undefined imports, local symbols and hidden symbols are excluded. Export types
are included: a name alone does not establish a callable function or its ABI. Missing
dynamic symbol sections produce an explicit error, rather than a false "no exports" result.

To obtain files, first connect with `sdb connect <tv-ip>:26101`, then check
`sdb devices` and `sdb -s <serial> capability`. Developer Mode must have the **computer's**
IP in *Host PC IP*, followed by a TV restart. Developer Mode does not guarantee a Linux
shell or permission to pull system files on retail TVs. If allowed, start with:

```sh
sdb -s <serial> pull /usr/lib/libvideoenhance.so ./libvideoenhance.so
```

A failed pull does not prove that the file is absent. If access is denied, keep the SDB
error and use an app running with ordinary app permissions for further diagnostics;
do not infer hardware availability from SDB permissions. If other readable candidate
libraries are found, inspect them too, particularly dependencies named by this report.
An exported alias still needs signature and struct-layout verification before calling it,
then testing on the real TV. Do not commit copied Samsung binaries to this repository.

## `server.py` — TV frame viewer and log receiver

Pretends to be an ESP32 on the network and shows what the TV sends:

- answers discovery on UDP 9003, so the TV service adds this PC to its targets (alongside any real ESP32s);
- receives color frames on UDP 9001 and draws them around a rectangle, with FPS;
- receives the TV service event log on HTTP 9000 (`CaptureStart`, `HwCondition`, `Frame`, `CaptureError`, …).

```sh
python3 tools/server.py
```

Start it, then wait up to 30 s — the service re-probes in the background (or press *Search now* in the TV launcher while it shows no controller). The PC must be in the same subnet as the TV, and the firewall must allow incoming UDP 9001/9003 and TCP 9000.

The `HwCondition` and `CaptureError` events are the quickest way to check whether a new TV model supports hardware capture (see [CONTRIBUTING.md](../docs/CONTRIBUTING.md)).

> `--relay-host <esp32-ip>` subscribes to a frame relay on the ESP32 (UDP 9002). The current firmware does not implement the relay, so this option has no effect yet.

## `led_tester.py` — test patterns for the ESP32

Sends frames in the same format as the TV service, so you can check wiring, color order and calibration without a TV.

```sh
python3 tools/led_tester.py --host <esp32-ip> --mode rainbow
python3 tools/led_tester.py --host <esp32-ip> --mode solid --color 255 0 0
python3 tools/led_tester.py --host <esp32-ip> --mode sides
python3 tools/led_tester.py --host <esp32-ip> --mode off
```

| Option | Default | Description |
|--------|---------|-------------|
| `--host` | required | ESP32 IP address |
| `--mode` | `rainbow` | `solid`, `rainbow` (rotating hue), `sweep` (dot chasing around), `sides` (top red, right green, bottom yellow, left blue — like the calibration preview), `off` |
| `--color R G B` | `255 255 255` | Color for `solid` |
| `--fps` | 30 | Frame rate |
| `--h` / `--v` | 6 / 4 | Samples per horizontal / vertical edge |
| `--port` | 9001 | UDP port |

The ESP32 must be in *Follow the picture* mode (`led_mode=1`). On Ctrl-C the tester sends one black frame.
