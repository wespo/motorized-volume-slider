# Board-specific helpers so the same firmware runs on Pico, Pico W, Pico 2
# and Pico 2 W. All four share the slider pinout (GP16-19, GP26, 3V3, AGND).

import machine
import sys


def name():
    return sys.implementation._machine  # e.g. "Raspberry Pi Pico2 with RP2350"


def smps_low_noise():
    """Put the on-board SMPS in PWM mode instead of power-save.

    Measured ~40% lower ADC noise on the pot. The mode pin is WL_GPIO1 (on
    the wireless chip) on W boards, and plain GP23 on non-W boards.
    """
    try:
        machine.Pin("WL_GPIO1", machine.Pin.OUT, value=1)  # Pico W / Pico 2 W
    except ValueError:
        machine.Pin(23, machine.Pin.OUT, value=1)          # Pico / Pico 2
