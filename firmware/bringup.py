# Hardware bring-up for the motorized slider. Run this from VS Code with
# MicroPico "Run current file" (it is not run at boot). Stop with Ctrl-C.
#
# Step 1 (pot only, no motor supply needed):
#   Slide the fader slowly end to end a few times. Copy the reported
#   ADC_MIN / ADC_MAX into config.py.
#
# Step 2 (motor; needs the external VM supply connected, <= 10 V):
#   Set RUN_MOTOR_TESTS = True. Keep fingers clear of the knob.
#   - Direction check: a positive drive must move the pot reading UP.
#     If it moves down, set MOTOR_DIRECTION = -1 in config.py.
#   - Deadband sweep: finds the smallest %duty that moves the fader.
#     Set DEADBAND in config.py a few percent above the reported value.

import time
import machine
from config import *

RUN_MOTOR_TESTS = False
POT_SECONDS = 20

adc = machine.ADC(PIN_POT_ADC)
ain1 = machine.PWM(machine.Pin(PIN_AIN1), freq=PWM_FREQ, duty_u16=0)
ain2 = machine.PWM(machine.Pin(PIN_AIN2), freq=PWM_FREQ, duty_u16=0)
nsleep = machine.Pin(PIN_NSLEEP, machine.Pin.OUT, value=0)


def read_pos(samples=16):
    total = 0
    for _ in range(samples):
        total += adc.read_u16()
    return total // samples


def coast():
    ain1.duty_u16(0)
    ain2.duty_u16(0)


def pulse(pct, ms):
    """Drive at signed pct %duty for ms, then coast. Returns pot change."""
    start = read_pos()
    off = 65535 - int(abs(pct) * 65535 / 100)
    if pct * MOTOR_DIRECTION > 0:
        ain1.duty_u16(65535)
        ain2.duty_u16(off)
    else:
        ain1.duty_u16(off)
        ain2.duty_u16(65535)
    time.sleep_ms(ms)
    coast()
    time.sleep_ms(150)
    return read_pos() - start


def pot_test():
    print("Pot test: slide the fader end to end for %d s..." % POT_SECONDS)
    lo, hi = 65535, 0
    noise = []
    end = time.ticks_add(time.ticks_ms(), POT_SECONDS * 1000)
    last_print = 0
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        raw = [adc.read_u16() for _ in range(16)]
        pos = sum(raw) // len(raw)
        noise.append(max(raw) - min(raw))
        lo, hi = min(lo, pos), max(hi, pos)
        now = time.ticks_ms()
        if time.ticks_diff(now, last_print) > 250:
            bar = "#" * (pos * 40 // 65535)
            print("%5d |%-40s| min %5d max %5d" % (pos, bar, lo, hi))
            last_print = now
        time.sleep_ms(10)
    noise.sort()
    print()
    print("ADC_MIN = %d" % lo)
    print("ADC_MAX = %d" % hi)
    print("Span: %d counts (%.1f%% of full scale)" % (hi - lo, (hi - lo) * 100 / 65535))
    print("Raw noise within 16 samples: median %d, worst %d counts"
          % (noise[len(noise) // 2], noise[-1]))
    if hi - lo < 40000:
        print("WARNING: small span. Check wiper on GP26 and track ends on 3V3 / AGND.")


def motor_tests():
    nsleep.value(1)
    try:
        print("\nDirection check (25% for 120 ms each way):")
        up = pulse(25, 120)
        down = pulse(-25, 120)
        print("  +drive moved %+d counts, -drive moved %+d counts" % (up, down))
        if up < 0 < down:
            print("  REVERSED: set MOTOR_DIRECTION = -1 in config.py")
        elif up <= 0 and down >= 0:
            print("  No movement: check VM supply, nSLEEP, AOUT wiring.")
            return

        print("\nDeadband sweep (80 ms pulses):")
        for pct in range(4, 41, 2):
            # Alternate direction so we don't walk into an end stop.
            moved = max(abs(pulse(pct, 80)), abs(pulse(-pct, 80)))
            print("  %2d%% -> %d counts" % (pct, moved))
            if moved > TOLERANCE_ADC // 2:
                print("Fader starts moving at ~%d%%. Suggest DEADBAND = %d" % (pct, pct + 3))
                break
    finally:
        coast()
        nsleep.value(0)


try:
    pot_test()
    if RUN_MOTOR_TESTS:
        motor_tests()
    else:
        print("\nMotor tests skipped (RUN_MOTOR_TESTS = False).")
finally:
    coast()
    nsleep.value(0)
