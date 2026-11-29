# Shared hardware configuration for main.py and bringup.py.
# Fader: PROFADER MVA4-1101 (UNC-B10K-10V): 10k linear track, 10 V motor.

DEBUG = True  # print '#...' state-change diagnostics over serial (host ignores them)

# ---- Pins (GPIO numbers, physical pin in comments) ----
PIN_POT_ADC = 26   # GP26 / ADC0, pin 31. Track ends to 3V3(OUT) pin 36 and AGND pin 33.
PIN_AIN1 = 16      # GP16, pin 21 -> DRV8833 AIN1
PIN_AIN2 = 17      # GP17, pin 22 -> DRV8833 AIN2
PIN_NSLEEP = 18    # GP18, pin 24 -> DRV8833 nSLEEP
PWM_FREQ = 20000   # 20 kHz: above hearing, below DRV8833's 250 kHz limit

# Touch sense: fader T --[10k]-- GP19 (pin 25) --[1M]-- 3V3(OUT) (pin 36)
PIN_TOUCH = 19
# Measured 2026-11-29: untouched 16-20 us, touched 60-128 us (median ~85).
TOUCH_ENABLED = True
TOUCH_THRESHOLD_US = 40  # rise time above this = finger on the knob

# Set to -1 if the motor drives away from the target (or swap AOUT1/AOUT2).
MOTOR_DIRECTION = 1

# ---- Pot calibration (raw read_u16 values mapped to 0% and 100%) ----
# Measured with bringup.py (2026-11-26): track ends read 3 and 65535, with
# ~65400-65535 at the top stop. Set slightly inside the ends so the motor can
# always reach 0% and 100%; the last ~0.3% of travel at each end clamps.
ADC_MIN = 200
ADC_MAX = 65300

# ---- Motion control ----
KP = 0.008             # %duty per ADC count of error
KI = 0.0002
KD = 0.002
DEADBAND = 12          # Minimum %duty that actually moves the fader (measure with bringup.py)
TOLERANCE_ADC = 600    # "Arrived" window, ~1% of full scale
MOVE_TIMEOUT_MS = 1500 # Give up and coast if a move takes longer (stall protection)

# ---- Manual-grab detection ----
GRAB_THRESHOLD_ADC = 1200  # Movement from rest that counts as a hand on the knob
MOVE_NOISE_ADC = 250       # Changes smaller than this are treated as ADC noise
GRAB_RELEASE_MS = 400      # Hand is "released" after the fader is still this long
SETTLE_MS = 150            # After a motor stop, let the fader settle before arming grab detection
TX_INTERVAL_MS = 40        # Minimum interval between volume reports to the host
