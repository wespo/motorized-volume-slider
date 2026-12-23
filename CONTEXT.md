# Motorized Hardware Volume Slider — Project Context & Architecture

## 1. Project Overview & Design Decisions
* **Goal:** A bi-directional, motorized desktop volume slider that stays synchronized with the host OS master volume.
* **Why USB Serial (CDC) instead of HID:** HID Consumer Control (`0xE9`/`0xEA`) only sends relative volume steps and gives no host-to-device feedback. Absolute positioning plus motor sync needs a bi-directional channel, so the Pico speaks newline-delimited ASCII over USB CDC to a small host daemon.
* **Hosts:** macOS (CoreAudio via `ctypes`) and Linux (PulseAudio / PipeWire via `pulsectl`, untested). Windows is out of scope.
* **MCU:** Raspberry Pi Pico 2 W (RP2350) running MicroPython 1.29. Also runs on Pico 2, Pico W and Pico (same pinout; `firmware/board.py` handles the SMPS mode pin: `WL_GPIO1` on W boards, GP23 otherwise). Recalibrate pot/touch and re-run the step test after a board swap.
* **Fader:** PROFADER MVA4-1101, labeled `UNC-B10K-10V` — 10 kΩ **linear (B)** track, **10 V** motor, touch-sense terminal labeled `T`.
* **Motor driver:** TI DRV8833 dual H-bridge breakout, powered from an external supply.

---

## 2. Repository Structure
* `firmware/` — uploaded to the Pico by MicroPico (`micropico.syncFolder`).
  * `main.py` — runs at boot: ADC sampling, PID, DRV8833 slow-decay PWM, grab detection, serial I/O.
  * `config.py` — pins, calibration, and tuning constants shared by both scripts.
  * `board.py` — board differences (Pico / Pico W / Pico 2 / Pico 2 W).
  * `touch.py` — capacitive touch sense on the fader's `T` terminal (RC rise-time).
  * `bringup.py` — hardware bring-up: pot and touch calibration, motor direction, deadband sweep, touch noise under drive.
* `host/` — uv project for the host daemon.
  * `host_sync.py` — serial link, auto-reconnect, and the echo-free `VolumeSync` logic.
  * `audio.py` — OS volume backends (`MacAudio`, `PulseAudio`).
  * `tests/` — pytest unit tests for the sync logic (no hardware needed).
* `.micropico`, `.vscode/settings.json` — MicroPico project marker and workspace settings.

---

## 3. Hardware Pinout & Wiring (Raspberry Pi Pico 2 W)

### Slide Potentiometer (Linear Track)
| Potentiometer Pin | Pico 2 W Pin | Physical Pin | Notes |
| :--- | :--- | :--- | :--- |
| **Track End 1 (100%; 0% if `FADER_REVERSED`)** | `3V3(OUT)` | Pin 36 | **3.3 V max.** Never connect to 5 V or VM. |
| **Wiper (Signal)** | `GP26` (`ADC0`) | Pin 31 | `read_u16()` scaled 0–65535 (12-bit ADC). |
| **Track End 2 (0%; 100% if `FADER_REVERSED`)** | `AGND` | Pin 33 | Analog ground reference. |

### Touch Sense (fader `T` terminal → metal knob/shaft)
| Connection | Pico 2 W Pin | Physical Pin | Notes |
| :--- | :--- | :--- | :--- |
| Fader `T` via **10 kΩ** series resistor | `GP19` | Pin 25 | Series resistor protects the GPIO from ESD at the knob |
| **1 MΩ** pull-up from `GP19` | `3V3(OUT)` | Pin 36 | Pull-**up**, not down: avoids RP2350 erratum E9 (weak pull-downs can latch near 2 V) |

Measured as RC rise time (`firmware/touch.py`): ~20 µs untouched, roughly 100 µs with a finger. Calibrate with `bringup.py`, then set `TOUCH_THRESHOLD_US` and `TOUCH_ENABLED = True`.

### DRV8833 H-Bridge Breakout Board
| DRV8833 Pin | Connection | Pico Physical Pin | Notes |
| :--- | :--- | :--- | :--- |
| **`AIN1`** | `GP16` | Pin 21 | PWM 20 kHz |
| **`AIN2`** | `GP17` | Pin 22 | PWM 20 kHz (same PWM slice as AIN1) |
| **`nSLEEP` (`SLP`)** | `GP18` | Pin 24 | High only while firmware runs; pulled low on exit |
| **`VM`** | External PSU | — | **≤ 10 V.** Motor is rated 10 V; DRV8833 absolute max is 10.8 V, so never use a 12 V supply. |
| **`GND`** | Common Ground | Any `GND` | PSU ground must be tied to Pico ground |
| **`AOUT1` / `AOUT2`** | Fader motor `+` / `-` | — | If reversed, set `MOTOR_DIRECTION = -1` in `config.py` |

---

## 4. Control Logic & Protocol

### Serial Protocol (USB CDC, newline-delimited ASCII)
* **Host → Pico:** `"0"`–`"100"` when the OS volume changes externally, and once on connect.
* **Pico → Host:** `"0"`–`"100"` while the user moves the fader (≥ 40 ms apart, final position always sent).
* **Pico → Host:** lines starting with `#` are diagnostics (e.g. `#ready`, `#timeout ...`); the host ignores them.

### Firmware State Machine (`main.py`)
* **IDLE** — motor coasting. A touch (if `TOUCH_ENABLED`) → **MANUAL**. Fallback without touch: after a move the fader gets `SETTLE_MS` to coast to rest, then moving more than `GRAB_THRESHOLD_ADC` from rest → **MANUAL**.
* **MOVING** — PID toward the host target. A touch aborts the move immediately (→ **MANUAL**); wherever the user releases becomes the new volume. Drive is clamped to at least `DEADBAND` % (plus a **breakaway boost** that ramps up while the fader is driven but not moving), so the motor never gives up short of the target. Arrival requires being within `TOLERANCE_ADC` **and** slower than `STOP_SPEED_ADC` → **BRAKING**. If the target isn't reached within `MOVE_TIMEOUT_MS` (e.g. no motor power) the motor coasts and `#timeout` is printed.
* **BRAKING** — both DRV8833 inputs high (motor shorted) for `BRAKE_MS`, then coast → **IDLE**; if the brake left it outside the window, back to **MOVING**. Without this, fast moves coasted up to 10% past the target.
* **MANUAL** — motor coasting, positions streamed to the host. Entered by touch: ends when the touch is released (a touch without movement sends nothing). Entered by movement: ends after `GRAB_RELEASE_MS` without movement. Host commands are ignored in this state.
* A `try/finally` coasts the motor and sleeps the driver whenever the program stops (Ctrl-C, MicroPico Stop, crash).
* Volume maps linearly between calibrated `ADC_MIN` and `ADC_MAX`; `FADER_REVERSED = True` swaps which end is 100% (the PID works in raw ADC counts, so `MOTOR_DIRECTION` is unaffected).

### DRV8833 Slow-Decay (Brake) PWM
* Forward: `AIN1 = 1`, `AIN2 = PWM(65535 − speed)`; reverse mirrors it. The PWM-high phase is brake (both high), giving crisp stops.
* Idle / manual: both inputs `0` (coast) so the knob moves freely by hand.

### Host Sync (`host_sync.py`)
* **Slider → OS:** the reader thread stores only the latest slider value; each 20 ms tick applies it. A fast slide never builds a backlog.
* **OS → slider:** after every set, the host reads the volume back and remembers it, so its own changes (even on devices with coarse volume steps) are never echoed. External changes are held back while the user is sliding (`USER_HOLD_S` = 0.5 s) and delivered after release.
* Auto-detects the Pico by USB VID `0x2E8A` and reconnects if it is unplugged.
* On connect, restarts the firmware (Ctrl-C, Ctrl-B, Ctrl-D → soft reboot runs `main.py`) and waits for `#ready`, since MicroPico/mpremote leave the board at the REPL.
* Opens the port with an exclusive (advisory `flock`) lock: a second `host_sync.py` is refused; tools that don't lock (mpremote) are not.
* Firmware reports use **hysteresis** (`VOL_HYSTERESIS`, 0.3%): a new volume is sent only once the fader is past the rounding midpoint, so a resting fader can't flicker between two values.

### macOS LaunchAgent (`scripts/`)
* `setup.sh` — one-time setup on a Mac (uv, host venv, tests, mpremote; optional `--upload-firmware`, `--enable-agent`). Refuses to upload if another program holds the port.
* `slider-agent.sh enable|disable|restart|status|logs` — LaunchAgent `local.motorized-volume-slider`, runs `host/.venv/bin/python -u host/host_sync.py` with `KeepAlive`, log at `~/Library/Logs/motorized-volume-slider.log`.

---

## 5. Setup, Bring-up & Tuning

### Host
```bash
cd host
uv sync                      # create .venv with pyserial (+ pulsectl on Linux)
uv run pytest                # sync-logic unit tests
uv run host_sync.py -v       # run the daemon (disconnect MicroPico in VS Code first)
```

### Bring-up order
1. **Pot + touch (no VM):** run `firmware/bringup.py` from MicroPico; slide end to end, then follow the hands-off / touch prompts. Copy `ADC_MIN` / `ADC_MAX` and `TOUCH_THRESHOLD_US` into `config.py`; set `TOUCH_ENABLED = True`.
2. **Motor (VM connected, ≤ 10 V):** set `RUN_MOTOR_TESTS = True` in `bringup.py`. Fix `MOTOR_DIRECTION` if reported reversed; set `DEADBAND` from the sweep result.
3. **Firmware:** upload `firmware/` (MicroPico "Upload project"), reset the Pico, then run the host daemon.

### Key Tuning Constants (`firmware/config.py`)
Measured on the PROFADER at VM = 9.1 V (2026-11-29): full-travel moves ~150–200 ms, 1–5% moves ~75–300 ms, all settling within 1%.
* `MOTOR_DIRECTION = -1`: this build's motor wiring is reversed relative to the pot.
* `KP = 0.008`, `KI = 0.0002`, `KD = 0.012`: PID gains. `KD` was raised from 0.002 to stop overshoot (the fader is fast and light). Raise `KP` if sluggish; raise `KD` if it overshoots.
* `DEADBAND = 15`: minimum % duty (fader starts moving at ~12% in `bringup.py`).
* `STALL_SPEED_ADC = 40`, `BOOST_STEP = 2`, `BOOST_MAX = 50`: breakaway boost for static friction on small moves.
* `STOP_SPEED_ADC = 200`, `BRAKE_MS = 40`: arrival speed limit and short-brake duration.
* `TOLERANCE_ADC = 600`: ~1% arrival window.
* `MOVE_TIMEOUT_MS = 1500`: stall protection; must exceed a full end-to-end travel time.
* `GRAB_THRESHOLD_ADC = 1200`, `GRAB_RELEASE_MS = 400`, `SETTLE_MS = 150`: grab detection; raise the threshold if coasting overshoot triggers false grabs.

### Potential Next Enhancements
1. **PIO touch measurement:** if software timing proves too noisy, move the RC rise-time measurement into an RP2 PIO state machine for cycle-accurate counts.
2. **Mute handling:** map OS mute to 0 / unmute when the fader moves up.
3. **Auto-start on Linux:** a `systemd --user` unit (macOS is done: `scripts/slider-agent.sh`).
4. **Conductive knob:** Proto-pasta conductive PLA knob bonded to the metal shaft (conductive paint/glue or a set screw); re-run the touch test afterwards.
