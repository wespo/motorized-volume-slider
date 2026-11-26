# Motorized Hardware Volume Slider — Project Context & Architecture

## 1. Project Overview & Design Decisions
* **Goal:** A bi-directional, motorized desktop volume slider that stays synchronized with the host OS master volume.
* **Why USB Serial (CDC) instead of HID:** HID Consumer Control (`0xE9`/`0xEA`) only sends relative volume steps and gives no host-to-device feedback. Absolute positioning plus motor sync needs a bi-directional channel, so the Pico speaks newline-delimited ASCII over USB CDC to a small host daemon.
* **Hosts:** macOS (CoreAudio via `ctypes`) and Linux (PulseAudio / PipeWire via `pulsectl`, untested). Windows is out of scope.
* **MCU:** Raspberry Pi Pico 2 W (RP2350) running MicroPython 1.29.
* **Fader:** PROFADER MVA4-1101, labeled `UNC-B10K-10V` — 10 kΩ **linear (B)** track, **10 V** motor, touch-sense terminal labeled `T`.
* **Motor driver:** TI DRV8833 dual H-bridge breakout, powered from an external supply.

---

## 2. Repository Structure
* `firmware/` — uploaded to the Pico by MicroPico (`micropico.syncFolder`).
  * `main.py` — runs at boot: ADC sampling, PID, DRV8833 slow-decay PWM, grab detection, serial I/O.
  * `config.py` — pins, calibration, and tuning constants shared by both scripts.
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
| **Track End 1 (100%)** | `3V3(OUT)` | Pin 36 | **3.3 V max.** Never connect to 5 V or VM. |
| **Wiper (Signal)** | `GP26` (`ADC0`) | Pin 31 | `read_u16()` scaled 0–65535 (12-bit ADC). |
| **Track End 2 (0%)** | `AGND` | Pin 33 | Analog ground reference. |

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
* **MOVING** — PID toward the host target. A touch aborts the move immediately (→ **MANUAL**); wherever the user releases becomes the new volume. Drive is clamped to at least `DEADBAND` % until within `TOLERANCE_ADC`, so the motor never gives up short of the target. If the target isn't reached within `MOVE_TIMEOUT_MS` (e.g. an end stop the pot can't reach, or no motor power) the motor coasts and `#timeout` is printed.
* **MANUAL** — motor coasting, positions streamed to the host. Entered by touch: ends when the touch is released (a touch without movement sends nothing). Entered by movement: ends after `GRAB_RELEASE_MS` without movement. Host commands are ignored in this state.
* A `try/finally` coasts the motor and sleeps the driver whenever the program stops (Ctrl-C, MicroPico Stop, crash).
* Volume maps linearly between calibrated `ADC_MIN` and `ADC_MAX`.

### DRV8833 Slow-Decay (Brake) PWM
* Forward: `AIN1 = 1`, `AIN2 = PWM(65535 − speed)`; reverse mirrors it. The PWM-high phase is brake (both high), giving crisp stops.
* Idle / manual: both inputs `0` (coast) so the knob moves freely by hand.

### Host Sync (`host_sync.py`)
* **Slider → OS:** the reader thread stores only the latest slider value; each 20 ms tick applies it. A fast slide never builds a backlog.
* **OS → slider:** after every set, the host reads the volume back and remembers it, so its own changes (even on devices with coarse volume steps) are never echoed. External changes are held back while the user is sliding (`USER_HOLD_S` = 0.5 s) and delivered after release.
* Auto-detects the Pico by USB VID `0x2E8A` and reconnects if it is unplugged.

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
* `KP = 0.008`, `KI = 0.0002`, `KD = 0.002`: starting PID gains. Raise `KP` if sluggish; raise `KD` if it overshoots/oscillates.
* `DEADBAND = 12`: minimum % duty that moves the fader; measure with `bringup.py`.
* `TOLERANCE_ADC = 600`: ~1% arrival window.
* `MOVE_TIMEOUT_MS = 1500`: stall protection; must exceed a full end-to-end travel time.
* `GRAB_THRESHOLD_ADC = 1200`, `GRAB_RELEASE_MS = 400`, `SETTLE_MS = 150`: grab detection; raise the threshold if coasting overshoot triggers false grabs.

### Potential Next Enhancements
1. **PIO touch measurement:** if software timing proves too noisy, move the RC rise-time measurement into an RP2 PIO state machine for cycle-accurate counts.
2. **Mute handling:** map OS mute to 0 / unmute when the fader moves up.
3. **Auto-start:** `launchd` LaunchAgent on macOS, `systemd --user` unit on Linux.
