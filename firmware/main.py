# Motorized volume slider firmware (Raspberry Pi Pico 2 W, MicroPython).
#
# Serial protocol over USB CDC, newline-delimited ASCII:
#   Host -> Pico: "0".."100"   move the fader to this volume
#   Pico -> Host: "0".."100"   the user moved the fader to this volume
#   Pico -> Host: "#..."       diagnostic message; the host ignores these
#
# States:
#   IDLE    motor coasting, fader at rest; watching for a hand on the knob
#   MOVING  driving toward a host-commanded target
#   MANUAL  a hand is moving the fader; motor coasts and we stream positions

import sys
import time
import select
import machine
from config import *

IDLE, MOVING, MANUAL = 0, 1, 2

adc = machine.ADC(PIN_POT_ADC)
ain1 = machine.PWM(machine.Pin(PIN_AIN1), freq=PWM_FREQ, duty_u16=0)
ain2 = machine.PWM(machine.Pin(PIN_AIN2), freq=PWM_FREQ, duty_u16=0)
nsleep = machine.Pin(PIN_NSLEEP, machine.Pin.OUT, value=0)

MAX_DUTY = 65535
ADC_SPAN = max(1, ADC_MAX - ADC_MIN)


def read_pos(samples=8):
    """Average several ADC reads to reduce motor/PWM noise."""
    total = 0
    for _ in range(samples):
        total += adc.read_u16()
    return total // samples


def adc_to_vol(pos):
    vol = round((pos - ADC_MIN) * 100 / ADC_SPAN)
    return max(0, min(100, vol))


def vol_to_adc(vol):
    return ADC_MIN + (vol * ADC_SPAN) // 100


def coast():
    ain1.duty_u16(0)
    ain2.duty_u16(0)


def drive(pid_out):
    """Slow-decay (brake) PWM. pid_out is signed %duty; magnitude is clamped
    to [DEADBAND, 100] so the motor never stalls just short of the target."""
    power = min(max(abs(pid_out), DEADBAND), 100)
    off = MAX_DUTY - int(power * MAX_DUTY / 100)
    # DRV8833: IN1=1, IN2=PWM -> forward with brake on the PWM-high phase.
    if pid_out * MOTOR_DIRECTION > 0:
        ain1.duty_u16(MAX_DUTY)
        ain2.duty_u16(off)
    else:
        ain1.duty_u16(off)
        ain2.duty_u16(MAX_DUTY)


class Slider:
    def __init__(self):
        now = time.ticks_ms()
        self.state = IDLE
        self.pos = read_pos()
        self.rest_pos = self.pos
        self.settle_until = now
        self.target = self.pos
        self.move_start = now
        self.integral = 0.0
        self.last_error = 0.0
        self.motion_pos = self.pos
        self.motion_ms = now
        self.last_sent_vol = -1
        self.last_tx_ms = now

    # ---- transitions ----
    def command(self, vol, now):
        if self.state == MANUAL:
            return  # the user's hand wins; the host stops sending while we stream
        self.target = vol_to_adc(vol)
        self.integral = 0.0
        self.last_error = float(self.target - self.pos)  # no derivative kick
        self.move_start = now
        self.state = MOVING

    def stop(self, now):
        coast()
        self.state = IDLE
        self.settle_until = time.ticks_add(now, SETTLE_MS)
        self.rest_pos = self.pos

    # ---- per-tick update ----
    def update(self, now):
        self.pos = read_pos()
        if self.state == MOVING:
            self._moving(now)
        elif self.state == MANUAL:
            self._manual(now)
        else:
            self._idle(now)

    def _moving(self, now):
        error = self.target - self.pos
        if abs(error) <= TOLERANCE_ADC:
            self.stop(now)
        elif time.ticks_diff(now, self.move_start) > MOVE_TIMEOUT_MS:
            self.stop(now)
            print("#timeout target=%d pos=%d" % (self.target, self.pos))
        else:
            self.integral = max(-15000.0, min(15000.0, self.integral + error))
            derivative = error - self.last_error
            self.last_error = error
            drive(KP * error + KI * self.integral + KD * derivative)

    def _idle(self, now):
        if time.ticks_diff(self.settle_until, now) > 0:
            self.rest_pos = self.pos  # still coasting to a stop after a move
        elif abs(self.pos - self.rest_pos) > GRAB_THRESHOLD_ADC:
            self.state = MANUAL
            self.motion_pos = self.pos
            self.motion_ms = now
            self._report(now, force=False)

    def _manual(self, now):
        if abs(self.pos - self.motion_pos) > MOVE_NOISE_ADC:
            self.motion_pos = self.pos
            self.motion_ms = now
        if time.ticks_diff(now, self.motion_ms) > GRAB_RELEASE_MS:
            self._report(now, force=True)  # make sure the final position is sent
            self.state = IDLE
            self.rest_pos = self.pos
            self.settle_until = now
        else:
            self._report(now, force=False)

    def _report(self, now, force):
        vol = adc_to_vol(self.pos)
        if vol == self.last_sent_vol:
            return
        if force or time.ticks_diff(now, self.last_tx_ms) >= TX_INTERVAL_MS:
            print(vol)
            self.last_sent_vol = vol
            self.last_tx_ms = now


def main():
    poll = select.poll()
    poll.register(sys.stdin, select.POLLIN)
    rx = ""
    slider = Slider()
    nsleep.value(1)
    print("#ready")

    while True:
        now = time.ticks_ms()

        # Non-blocking line reader: never waits on a partial line.
        for _ in range(32):
            if not poll.poll(0):
                break
            ch = sys.stdin.read(1)
            if ch in "\r\n":
                if rx.isdigit():
                    slider.command(max(0, min(100, int(rx))), now)
                rx = ""
            elif len(rx) < 8:
                rx += ch

        slider.update(now)
        time.sleep_ms(10)


try:
    main()
finally:
    # Runs on Ctrl-C / MicroPico "Stop" / any crash: never leave the motor powered.
    coast()
    nsleep.value(0)
