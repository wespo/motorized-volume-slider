# Hardware bring-up for the motorized slider. Run this from VS Code with
# MicroPico "Run current file" (it is not run at boot). Stop with Ctrl-C.
# Turn individual tests on/off with the RUN_* flags below.
#
# Pot test (no motor supply needed):
#   Slide the fader slowly end to end. Copy ADC_MIN / ADC_MAX into config.py.
#
# Touch test (no motor supply needed):
#   Hands off when told, then hold the knob when told. Copy the suggested
#   TOUCH_THRESHOLD_US into config.py and set TOUCH_ENABLED = True.
#
# Motor tests (external VM supply connected, <= 10 V; keep fingers clear):
#   - Direction: a positive drive must move the pot reading UP.
#     If it moves down, set MOTOR_DIRECTION = -1 in config.py.
#   - Deadband sweep: smallest %duty that moves the fader -> DEADBAND.
#   - Touch noise: checks the motor's electrical noise doesn't fake a touch.

import time
import machine
from config import *
from touch import Touch
import board

RUN_POT_TEST = True
RUN_TOUCH_TEST = True
RUN_MOTOR_TESTS = False   # needs VM supply connected
POT_SECONDS = 20

adc = machine.ADC(PIN_POT_ADC)
ain1 = machine.PWM(machine.Pin(PIN_AIN1), freq=PWM_FREQ, duty_u16=0)
ain2 = machine.PWM(machine.Pin(PIN_AIN2), freq=PWM_FREQ, duty_u16=0)
nsleep = machine.Pin(PIN_NSLEEP, machine.Pin.OUT, value=0)
touch = Touch(PIN_TOUCH, TOUCH_THRESHOLD_US)
board.smps_low_noise()  # lower ADC noise, as in main.py
print("Board:", board.name())


def read_pos(samples=16):
    total = 0
    for _ in range(samples):
        total += adc.read_u16()
    return total // samples


def coast():
    ain1.duty_u16(0)
    ain2.duty_u16(0)


def drive(pct):
    off = 65535 - int(abs(pct) * 65535 / 100)
    if pct * MOTOR_DIRECTION > 0:
        ain1.duty_u16(65535)
        ain2.duty_u16(off)
    else:
        ain1.duty_u16(off)
        ain2.duty_u16(65535)


def pulse(pct, ms):
    """Drive at signed pct %duty for ms, then coast. Returns pot change."""
    start = read_pos()
    drive(pct)
    time.sleep_ms(ms)
    coast()
    time.sleep_ms(150)
    return read_pos() - start


def countdown(msg, seconds=3):
    print(msg)
    for s in range(seconds, 0, -1):
        print("  %d..." % s)
        time.sleep(1)


def pot_test():
    print("== Pot test: slide the fader end to end for %d s" % POT_SECONDS)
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


def sample_touch(seconds):
    vals = []
    end = time.ticks_add(time.ticks_ms(), seconds * 1000)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        vals.append(touch.read_us())
        time.sleep_ms(10)
    vals.sort()
    return vals


def stats(vals):
    return "min %d  median %d  max %d us" % (vals[0], vals[len(vals) // 2], vals[-1])


def touch_test():
    print("\n== Touch test (GP%d)" % PIN_TOUCH)
    countdown("HANDS OFF the knob and the fader.")
    off = sample_touch(4)
    print("  untouched: " + stats(off))
    if off[-1] >= 2000:
        print("  Pin never rises: check the 1M pull-up from GP%d to 3V3." % PIN_TOUCH)
        return
    countdown("Now TOUCH AND HOLD the metal knob.")
    on = sample_touch(4)
    print("  touched:   " + stats(on))

    gap_lo, gap_hi = off[-1], on[len(on) // 10]  # worst untouched vs 10th-pct touched
    print()
    if gap_hi <= gap_lo * 1.5:
        print("Touch is NOT clearly distinguishable. Check that T reaches the knob")
        print("metal (multimeter), and the 10k/1M wiring. Leave TOUCH_ENABLED = False.")
    else:
        thr = (gap_lo + gap_hi) // 2
        print("TOUCH_THRESHOLD_US = %d" % thr)
        print("TOUCH_ENABLED = True")
        print("(margin: untouched max %d, touched 10th pct %d)" % (gap_lo, gap_hi))


def motor_tests():
    nsleep.value(1)
    try:
        print("\n== Direction check (25% for 120 ms each way)")
        up = pulse(25, 120)
        down = pulse(-25, 120)
        print("  +drive moved %+d counts, -drive moved %+d counts" % (up, down))
        if up < 0 < down:
            print("  REVERSED: set MOTOR_DIRECTION = -1 in config.py")
        elif up <= 0 and down >= 0:
            print("  No movement: check VM supply, nSLEEP, AOUT wiring.")
            return

        print("\n== Deadband sweep (80 ms pulses)")
        for pct in range(4, 41, 2):
            # Alternate direction so we don't walk into an end stop.
            moved = max(abs(pulse(pct, 80)), abs(pulse(-pct, 80)))
            print("  %2d%% -> %d counts" % (pct, moved))
            if moved > TOLERANCE_ADC // 2:
                print("Fader starts moving at ~%d%%. Suggest DEADBAND = %d" % (pct, pct + 3))
                break

        print("\n== Touch noise while driving (hands off!)")
        countdown("Keep hands clear; motor will run back and forth.", 2)
        worst = 0
        for pct in (40, -40, 100, -100):
            drive(pct)
            for _ in range(30):  # ~15 ms of sampling per direction
                worst = max(worst, touch.read_us())
            coast()
            time.sleep_ms(150)
        print("  worst untouched reading while driving: %d us" % worst)
        if TOUCH_THRESHOLD_US and worst > TOUCH_THRESHOLD_US:
            print("  WARNING: motor noise exceeds TOUCH_THRESHOLD_US; false touches likely.")
        elif TOUCH_THRESHOLD_US:
            print("  OK: below TOUCH_THRESHOLD_US = %d" % TOUCH_THRESHOLD_US)
    finally:
        coast()
        nsleep.value(0)


try:
    if RUN_POT_TEST:
        pot_test()
    if RUN_TOUCH_TEST:
        touch_test()
    if RUN_MOTOR_TESTS:
        motor_tests()
    else:
        print("\nMotor tests skipped (RUN_MOTOR_TESTS = False).")
finally:
    coast()
    nsleep.value(0)
