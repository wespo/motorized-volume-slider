# Capacitive touch sense for the fader's T terminal (metal knob/shaft).
#
# Wiring: T --[10k]-- GPIO --[1M]-- 3V3
#
# Measurement: drive the pin low to discharge, release it, and time how long
# the 1M pull-up takes to bring it to a logic high. A finger adds ~100 pF,
# stretching the rise from ~20 us to ~100 us. Pulling UP (not down) avoids
# RP2350 erratum E9, where a weakly pulled-down input can latch near 2 V.

import machine
import time


class Touch:
    def __init__(self, pin_num, threshold_us, on_count=3, off_count=3):
        self.pin = machine.Pin(pin_num, machine.Pin.IN, pull=None)
        self.threshold_us = threshold_us
        self.on_count = on_count    # consecutive readings to register a touch
        self.off_count = off_count  # consecutive readings to register release
        self._streak = 0
        self.touched = False

    def measure(self, timeout_us=2000):
        """Rise time in microseconds (timeout_us if it never rises)."""
        pin = self.pin
        pin.init(machine.Pin.OUT, value=0)
        time.sleep_us(20)                  # fully discharge
        pin.init(machine.Pin.IN, pull=None)
        t = machine.time_pulse_us(pin, 0, timeout_us)
        return timeout_us if t < 0 else t

    def read_us(self):
        """Median of 3 to reject single-sample noise spikes."""
        a, b, c = self.measure(), self.measure(), self.measure()
        return sorted((a, b, c))[1]

    def update(self):
        """Take one reading and update the debounced `touched` state."""
        raw = self.read_us() > self.threshold_us
        if raw != self.touched:
            self._streak += 1
            if self._streak >= (self.on_count if raw else self.off_count):
                self.touched = raw
                self._streak = 0
        else:
            self._streak = 0
        return self.touched
