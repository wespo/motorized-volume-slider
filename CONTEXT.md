# Motorized Hardware Volume Slider — Project Context & Architecture

## 1. Project Overview & Design Decisions
* **Goal:** Build a bi-directional, motorized desktop hardware volume slider that stays synchronized with the host operating system's master volume.
* **Why USB Serial (CDC) instead of Standard HID:** Standard USB HID Consumer Control (`0xE9` Volume Up / `0xEA` Volume Down) only supports relative volume steps and does not provide host-to-device volume feedback. To support absolute slider positioning and motor synchronization when the OS volume changes externally (e.g., via keyboard/mouse), this system uses bi-directional USB Serial (`115200` baud) paired with a lightweight Python companion daemon on the host machine.
* **Target Host Operating Systems:** Linux (PulseAudio / PipeWire via `pulsectl`) and macOS (CoreAudio via `osascript`). Windows is out of scope.
* **Microcontroller & Firmware:** Raspberry Pi Pico 2 W running MicroPython.
* **Motor Driver:** TI DRV8833 dual H-Bridge breakout board.

---

## 2. Repository Structure
* `firmware/main.py` — MicroPython script to flash onto the Raspberry Pi Pico 2 W. Handles ADC sampling, PID control loop, DRV8833 slow-decay PWM driving, manual-grab detection, and serial I/O.
* `host/host_sync.py` — Cross-platform Python companion script for Linux and macOS. Auto-discovers the Pico serial port (`VID: 0x2E8A`), monitors OS master volume, and syncs values with the Pico.
* `host/requirements.txt` — Python dependencies for the host daemon (`pyserial`, and `pulsectl` on Linux).
* `CONTEXT.md` — This architectural specification and handoff document.

---

## 3. Hardware Pinout & Wiring (Raspberry Pi Pico 2 W)

### Slide Potentiometer (Linear Track)
| Potentiometer Pin | Pico 2 W Pin | Physical Pin | Notes |
| :--- | :--- | :--- | :--- |
| **Track End 1 (100%)** | `3V3(OUT)` | Pin 36 | **3.3V max.** Do NOT connect to 5V or ADC will be damaged. |
| **Wiper (Signal)** | `GP26` (`ADC0`) | Pin 31 | 16-bit scaled ADC read (`0`–`65535`). |
| **Track End 2 (0%)** | `AGND` / `GND` | Pin 33 | Analog ground reference. |

### DRV8833 H-Bridge Breakout Board
| DRV8833 Pin | Connection | Pico Physical Pin | Notes |
| :--- | :--- | :--- | :--- |
| **`AIN1`** | `GP16` | Pin 21 | PWM Channel 1 (20 kHz) |
| **`AIN2`** | `GP17` | Pin 22 | PWM Channel 2 (20 kHz) |
| **`nSLEEP` (`SLP`)** | `GP18` | Pin 24 | Driven `HIGH` (`1`) to enable driver |
| **`VM`** | External PSU | — | Motor supply voltage (typically 5V–10V per fader spec) |
| **`GND`** | Common Ground | Any `GND` | Must share ground between Pico 2 W and motor PSU |
| **`AOUT1` / `AOUT2`** | Fader Motor `+` / `-` | — | Swap wires or `AIN1`/`AIN2` pins if motor moves in reverse |

---

## 4. Control Logic & Protocol Details

### Serial Protocol (`115200` baud, newline-delimited ASCII)
* **Host -> Pico:** Sends integer string `"0"` through `"100"` followed by `\n` whenever the OS master volume changes externally (and once on startup).
* **Pico -> Host:** Prints integer string `"0"` through `"100"` followed by `\n` (throttled to every `40ms`) when the user manually moves the fader.

### DRV8833 Slow-Decay (Brake) PWM
* Unlike enable/direction H-bridges, the DRV8833 uses two PWM inputs (`AIN1`, `AIN2`).
* **Active Drive:** Uses **slow-decay mode** by holding one input `HIGH` (`65535`) and pulsing the opposite input with `65535 - speed_u16`. This provides dynamic braking on every PWM off-cycle, minimizing coasting and PID overshoot.
* **Idle / Manual Touch:** Sets both `AIN1` and `AIN2` to `0` (coast mode) when within `TOLERANCE_ADC` or during manual override so the user feels minimal mechanical resistance.

### Manual Grab / Override Detection
* Because not all motorized faders include a dedicated capacitive touch-sense track, `firmware/main.py` implements software grab detection:
  1. When `motor_active` is `False` (fader is at rest at its target) and `abs(target_adc - current_adc)` exceeds `TOLERANCE_ADC * 2`, the firmware assumes a human grabbed the knob.
  2. It triggers a `400ms` `manual_override_until` window, coasting the motor, continuously updating `target_adc` to track the user's hand, and streaming the new volume percentage to the host.

---

## 5. Setup & Tuning Notes for IDE Toolchain

### Host Setup
```bash
pip install -r host/requirements.txt
python3 host/host_sync.py
```

### Key Tuning Constants (`firmware/main.py`)
* `KP = 0.008`, `KI = 0.0002`, `KD = 0.002`: Baseline PID gains for a 10k linear motorized fader. Increase `KP` if movement is sluggish; increase `KD` if it oscillates around the target.
* `DEADBAND = 12`: Minimum PWM duty percentage required to overcome static friction (stiction) in the fader belt/gears. Increase slightly (e.g., `15`–`20`) if the motor hums without moving on small adjustments.
* `TOLERANCE_ADC = 600`: ~1% deadzone around target position (`65535` full scale) to prevent hunting/jitter.

### Potential Next Enhancements
1. **Logarithmic (Audio) Taper Mapping:** If the physical potentiometer is a log-taper (`10kA`) rather than linear (`10kB`), apply an exponential/logarithmic curve transform between `current_adc` and `0–100` volume percentage.
2. **Hardware Touch-Sense Pin:** If the fader includes a capacitive touch pin, wire it to an available GPIO with a pull-down/touch check to immediately assert `coast_motor()` on touch instead of relying solely on position-error delta.
3. **Auto-Start Service:** Package `host/host_sync.py` as a `systemd --user` service on Linux or a `launchd` `LaunchAgent` on macOS.
