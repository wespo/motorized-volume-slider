# Shared hardware configuration for main.py and bringup.py.
# Fader: PROFADER MVA4-1101 (UNC-B10K-10V): 10k linear track, 10 V motor.

DEBUG = False  # True: print '#...' state-change diagnostics over serial (host ignores them)

# ---- Pins (GPIO numbers, physical pin in comments) ----
PIN_POT_ADC = 26   # GP26 / ADC0, pin 31. Track ends to 3V3(OUT) pin 36 and AGND pin 33.
PIN_AIN1 = 16      # GP16, pin 21 -> DRV8833 AIN1
PIN_AIN2 = 17      # GP17, pin 22 -> DRV8833 AIN2
PIN_NSLEEP = 18    # GP18, pin 24 -> DRV8833 nSLEEP
PWM_FREQ = 20000   # 20 kHz: above hearing, below DRV8833's 250 kHz limit

# Touch sense: fader T --[10k]-- GP19 (pin 25) --[1M]-- 3V3(OUT) (pin 36)
PIN_TOUCH = 19
# Measured 2026-12-12 (perfboard + conductive PLA knob, ~900 ohm to shaft):
# untouched 15-17 us, firm grip 67-114 us, light fingertip 40-71 us.
TOUCH_ENABLED = True
TOUCH_THRESHOLD_US = 28  # rise time above this = finger on the knob (was 40: light touches hit the edge)

# Set to -1 if the motor drives away from the target (or swap AOUT1/AOUT2).
MOTOR_DIRECTION = -1  # measured 2026-11-29: +drive moved the pot reading down

# ---- Pot calibration (raw read_u16 values mapped to 0% and 100%) ----
# Measured with bringup.py (2026-11-26): track ends read 3 and 65535, with
# ~65400-65535 at the top stop. Set slightly inside the ends so the motor can
# always reach 0% and 100%; the last ~0.3% of travel at each end clamps.
ADC_MIN = 200
ADC_MAX = 65300

# ---- Motion control ----
KP = 0.008             # %duty per ADC count of error
KI = 0.0002
KD = 0.012             # damping: starts braking ~20% out at full speed (was 0.002: overshot)
DEADBAND = 15          # %duty; fader starts moving at ~12% (bringup 2026-11-29)
TOLERANCE_ADC = 600    # "Arrived" window, ~1% of full scale
MOVE_TIMEOUT_MS = 1500 # Give up and coast if a move takes longer (full travel measured ~150 ms)
STOP_SPEED_ADC = 200   # "Arrived" also requires speed below this (counts per ~12 ms tick)
BRAKE_MS = 40          # Short-brake time on arrival before coasting
STALL_SPEED_ADC = 40   # Driven but slower than this (counts per tick) = stuck on static friction
BOOST_STEP = 2         # Breakaway boost: +%duty per stuck tick...
BOOST_MAX = 50         # ...up to this total minimum power

# ---- Manual-grab detection ----
GRAB_THRESHOLD_ADC = 1200  # Movement from rest that counts as a hand on the knob
MOVE_NOISE_ADC = 250       # Changes smaller than this are treated as ADC noise
GRAB_RELEASE_MS = 400      # Hand is "released" after the fader is still this long
SETTLE_MS = 150            # After a motor stop, let the fader settle before arming grab detection
TX_INTERVAL_MS = 40        # Minimum interval between volume reports to the host
VOL_HYSTERESIS = 0.3       # Report a new volume only 0.3% past the rounding midpoint (no 21/22 flicker)
