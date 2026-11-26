import machine
import select
import sys
import time

# ==========================================
# 1. PIN CONFIGURATION
# ==========================================
# Slide Potentiometer Wiper -> GP26 (ADC0, Physical Pin 31)
POT_ADC = machine.ADC(26)

# DRV8833 H-Bridge Pins
AIN1 = machine.PWM(machine.Pin(16))     # Physical Pin 21
AIN2 = machine.PWM(machine.Pin(17))     # Physical Pin 22
SLP = machine.Pin(18, machine.Pin.OUT)  # Physical Pin 24 (nSLEEP)

AIN1.freq(20000)  # 20 kHz PWM avoids audible motor whine
AIN2.freq(20000)
SLP.value(1)      # Enable DRV8833 driver

# ==========================================
# 2. PID & CONTROL PARAMETERS
# ==========================================
KP = 0.008           # Proportional gain (tune if sluggish or oscillating)
KI = 0.0002          # Integral gain (helps overcome static friction)
KD = 0.002           # Derivative gain (dampens overshoot)

DEADBAND = 12        # Minimum PWM % needed to overcome motor static friction
TOLERANCE_ADC = 600  # ~1% of 65535; stops motor when close enough to target
MAX_DUTY = 65535

# ==========================================
# 3. STATE VARIABLES
# ==========================================
integral = 0.0
last_error = 0.0
target_adc = POT_ADC.read_u16()
motor_active = False
manual_override_until = 0

last_sent_vol = -1
last_tx_time = 0

# Non-blocking USB Serial listener
poll = select.poll()
poll.register(sys.stdin, select.POLLIN)

# ==========================================
# 4. HELPER FUNCTIONS
# ==========================================
def read_smoothed_adc(samples=8):
    """Averages multiple ADC reads to reduce electrical noise from the motor."""
    total = 0
    for _ in range(samples):
        total += POT_ADC.read_u16()
    return total // samples

def coast_motor():
    """Lets the fader move freely when the user grabs it by hand."""
    global motor_active
    AIN1.duty_u16(0)
    AIN2.duty_u16(0)
    motor_active = False

def drive_motor(pid_output):
    """Drives DRV8833 using slow-decay (brake) PWM for crisp stops."""
    global motor_active

    # Stop and coast once within target tolerance so user can easily grab the knob
    if abs(pid_output) < DEADBAND:
        coast_motor()
        return

    motor_active = True

    # Clamp output between DEADBAND and 100%
    power_pct = min(max(abs(pid_output), DEADBAND), 100.0)
    speed_u16 = int((power_pct / 100.0) * MAX_DUTY)

    # Slow-decay mode: hold one pin HIGH (MAX_DUTY) and pulse the other
    inv_speed = MAX_DUTY - speed_u16

    if pid_output > 0:
        AIN1.duty_u16(MAX_DUTY)
        AIN2.duty_u16(inv_speed)
    else:
        AIN1.duty_u16(inv_speed)
        AIN2.duty_u16(MAX_DUTY)

# ==========================================
# 5. MAIN CONTROL LOOP (100 Hz)
# ==========================================
while True:
    now = time.ticks_ms()
    current_adc = read_smoothed_adc()
    current_vol = int(round((current_adc / 65535.0) * 100))

    # --- A. Check for New Target Volume from PC ---
    if poll.poll(0):
        line = sys.stdin.readline().strip()
        if line.isdigit():
            new_vol = max(0, min(100, int(line)))
            target_adc = int((new_vol / 100.0) * 65535)
            integral = 0.0
            manual_override_until = 0  # Cancel manual pause when PC commands move
            motor_active = True

    # --- B. Detect Manual User Grab ---
    # If the motor is resting (not active) and the fader moves significantly,
    # a human is moving it. Pause motor control briefly so it doesn't fight back.
    error = target_adc - current_adc
    if not motor_active and abs(error) > (TOLERANCE_ADC * 2):
        manual_override_until = time.ticks_add(now, 400)

    # --- C. Run PID or Yield to User ---
    if time.ticks_diff(manual_override_until, now) > 0:
        # User is actively sliding the pot: keep motor off and update target to follow hand
        coast_motor()
        target_adc = current_adc
        integral = 0.0
        last_error = 0.0

        # Send updated volume back to PC (throttled to every 40ms)
        if current_vol != last_sent_vol and time.ticks_diff(now, last_tx_time) > 40:
            print(current_vol)
            last_sent_vol = current_vol
            last_tx_time = now
    else:
        # Normal PID tracking toward PC target
        if abs(error) <= TOLERANCE_ADC:
            coast_motor()
            integral = 0.0
            last_error = 0.0
        else:
            integral = max(-15000.0, min(15000.0, integral + error))
            derivative = error - last_error
            pid_out = (KP * error) + (KI * integral) + (KD * derivative)
            drive_motor(pid_out)
            last_error = error

    time.sleep_ms(10)
