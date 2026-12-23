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
#   MANUAL  a hand is on / moving the fader; motor coasts and we stream positions
#
# A hand is detected by the touch-sense pin (if TOUCH_ENABLED) or, as a
# fallback, by the fader moving away from where the motor left it.

import sys
import time
import select
import machine
from config import *
from touch import Touch
import board

IDLE, MOVING, MANUAL, BRAKING = 0, 1, 2, 3

adc = machine.ADC(PIN_POT_ADC)
ain1 = machine.PWM(machine.Pin(PIN_AIN1), freq=PWM_FREQ, duty_u16=0)
ain2 = machine.PWM(machine.Pin(PIN_AIN2), freq=PWM_FREQ, duty_u16=0)
nsleep = machine.Pin(PIN_NSLEEP, machine.Pin.OUT, value=0)
touch = Touch(PIN_TOUCH, TOUCH_THRESHOLD_US, on_count=2) if TOUCH_ENABLED else None

board.smps_low_noise()  # ~40% lower pot ADC noise; works on W and non-W boards

MAX_DUTY = 65535
ADC_SPAN = max(1, ADC_MAX - ADC_MIN)


def read_pos(samples=8):
    """Average several ADC reads to reduce motor/PWM noise."""
    total = 0
    for _ in range(samples):
        total += adc.read_u16()
    return total // samples


def adc_to_vol_exact(pos):
    """Unrounded, unclamped volume for a pot reading."""
    vol = (pos - ADC_MIN) * 100 / ADC_SPAN
    return 100 - vol if FADER_REVERSED else vol


def adc_to_vol(pos):
    return max(0, min(100, round(adc_to_vol_exact(pos))))


def vol_to_adc(vol):
    if FADER_REVERSED:
        vol = 100 - vol
    return ADC_MIN + (vol * ADC_SPAN) // 100


def debug(msg):
    if DEBUG:
        print("#" + msg)  # '#' lines are ignored by the host


def coast():
    ain1.duty_u16(0)
    ain2.duty_u16(0)


def brake():
    """Both inputs high: motor terminals shorted -> strong dynamic braking."""
    ain1.duty_u16(MAX_DUTY)
    ain2.duty_u16(MAX_DUTY)


def drive(pid_out, min_power=DEADBAND):
    """Slow-decay (brake) PWM. pid_out is signed %duty; magnitude is clamped
    to [min_power, 100] so the motor never stalls just short of the target."""
    power = min(max(abs(pid_out), min_power), 100)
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
        self.manual_by_touch = False
        self.brake_until = now
        self.boost = 0
        self.settle_pending = False
        self.last_sent_vol = -1
        self.last_tx_ms = now

    # ---- transitions ----
    def command(self, vol, now):
        if self.state == MANUAL:
            debug("cmd %d ignored (manual)" % vol)
            return  # the user's hand wins; the host stops sending while we stream
        debug("cmd %d from pos %d%%" % (vol, adc_to_vol(self.pos)))
        self.target = vol_to_adc(vol)
        self.integral = 0.0
        self.boost = 0
        self.last_error = float(self.target - self.pos)  # no derivative kick
        self.move_start = now
        self.state = MOVING

    def stop(self, now, reason="arrived"):
        coast()
        if self.state in (MOVING, BRAKING):
            debug("%s at %d%% after %d ms" % (reason, adc_to_vol(self.pos), time.ticks_diff(now, self.move_start)))
        self.state = IDLE
        self.settle_until = time.ticks_add(now, SETTLE_MS)
        self.rest_pos = self.pos

    def grab(self, now, by_touch, interrupted_move=False):
        coast()
        debug("grab (%s) at %d%%" % ("touch" if by_touch else "moved", adc_to_vol(self.pos)))
        self.state = MANUAL
        self.manual_by_touch = by_touch
        self.motion_pos = self.pos
        self.motion_ms = now
        if interrupted_move:
            # The host's target was never reached: wherever the user lets go
            # becomes the new volume, so make sure the release reports it.
            self.last_sent_vol = -1
        elif by_touch:
            # A touch alone isn't a change; only report once the fader moves.
            self.last_sent_vol = adc_to_vol(self.pos)
        else:
            self._report(now, force=False)  # already moved past the threshold

    # ---- per-tick update ----
    def update(self, now):
        self.pos = read_pos()
        touched = touch.update() if touch else False
        if self.state == MOVING:
            self._moving(now, touched)
        elif self.state == BRAKING:
            self._braking(now, touched)
        elif self.state == MANUAL:
            self._manual(now, touched)
        else:
            self._idle(now, touched)

    def _moving(self, now, touched):
        error = self.target - self.pos
        derivative = error - self.last_error  # -(fader speed), ADC counts per tick
        self.last_error = error
        if touched:
            self.grab(now, by_touch=True, interrupted_move=True)  # yield immediately
        elif time.ticks_diff(now, self.move_start) > MOVE_TIMEOUT_MS:
            self.stop(now, reason="timeout (target %d%%, motor power?)" % adc_to_vol(self.target))
        elif abs(error) <= TOLERANCE_ADC and abs(derivative) <= STOP_SPEED_ADC:
            # In the window and nearly stopped: brake hard, then let go.
            brake()
            self.state = BRAKING
            self.brake_until = time.ticks_add(now, BRAKE_MS)
        else:
            # Still outside the window, or inside but moving too fast to stop.
            # Breakaway boost: if driven but not moving (static friction),
            # ramp the minimum power until it breaks free; reset once moving.
            if abs(derivative) < STALL_SPEED_ADC:
                self.boost = min(self.boost + BOOST_STEP, BOOST_MAX - DEADBAND)
            else:
                self.boost = 0
            self.integral = max(-15000.0, min(15000.0, self.integral + error))
            drive(KP * error + KI * self.integral + KD * derivative, DEADBAND + self.boost)

    def _braking(self, now, touched):
        if touched:
            self.grab(now, by_touch=True, interrupted_move=True)
        elif time.ticks_diff(now, self.brake_until) >= 0:
            if abs(self.target - self.pos) <= TOLERANCE_ADC:
                self.stop(now)
            else:
                self.state = MOVING  # braked outside the window: keep correcting
                self.last_error = float(self.target - self.pos)

    def _idle(self, now, touched):
        if touched:
            self.grab(now, by_touch=True)
        elif time.ticks_diff(self.settle_until, now) > 0:
            self.rest_pos = self.pos  # still coasting to a stop after a move
            self.settle_pending = True
        elif self.settle_pending:
            self.settle_pending = False
            debug("settled at %d%%" % adc_to_vol(self.pos))
        elif abs(self.pos - self.rest_pos) > GRAB_THRESHOLD_ADC:
            self.grab(now, by_touch=False)  # fallback: moved without a detected touch

    def _manual(self, now, touched):
        if touched and not self.manual_by_touch:
            # A fast grab trips the movement check before touch debounce
            # confirms; once it does, release on lift-off instead of stillness.
            self.manual_by_touch = True
            debug("grab confirmed by touch")
        if abs(self.pos - self.motion_pos) > MOVE_NOISE_ADC:
            self.motion_pos = self.pos
            self.motion_ms = now
        if self.manual_by_touch:
            released = not touched
        else:
            released = time.ticks_diff(now, self.motion_ms) > GRAB_RELEASE_MS
        if released:
            self._report(now, force=True)  # make sure the final position is sent
            debug("release at %d%%" % adc_to_vol(self.pos))
            self.state = IDLE
            self.rest_pos = self.pos
            self.settle_until = now
        else:
            self._report(now, force=False)

    def _report(self, now, force):
        """Send the fader's volume. force bypasses the rate limit only."""
        vol = adc_to_vol(self.pos)
        if vol == self.last_sent_vol:
            return
        if self.last_sent_vol >= 0:
            # Hysteresis: a fader resting on a 21/22 boundary must not flicker.
            # Require moving past the midpoint by VOL_HYSTERESIS percent.
            exact = adc_to_vol_exact(self.pos)
            if 0 < vol < 100 and abs(exact - self.last_sent_vol) < 0.5 + VOL_HYSTERESIS:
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
    debug("board: " + board.name())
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
