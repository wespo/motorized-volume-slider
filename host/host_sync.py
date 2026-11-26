import platform
import subprocess
import threading
import time
import serial
import serial.tools.list_ports

OS_TYPE = platform.system()  # 'Linux' or 'Darwin' (macOS)

# --- Audio Backend Setup ---
if OS_TYPE == "Linux":
    import pulsectl
    pulse = pulsectl.Pulse('pico-volume-slider')

    def get_os_volume():
        sink = pulse.get_sink_by_name(pulse.server_info().default_sink_name)
        return int(round(pulse.volume_get_all_chans(sink) * 100))

    def set_os_volume(vol_percent):
        sink = pulse.get_sink_by_name(pulse.server_info().default_sink_name)
        pulse.volume_set_all_chans(sink, vol_percent / 100.0)

elif OS_TYPE == "Darwin":  # macOS
    def get_os_volume():
        cmd = "osascript -e 'output volume of (get volume settings)'"
        res = subprocess.check_output(cmd, shell=True).decode().strip()
        return int(res)

    def set_os_volume(vol_percent):
        subprocess.run(
            ["osascript", "-e", f"set volume output volume {vol_percent}"],
            stdout=subprocess.DEVNULL
        )
else:
    raise RuntimeError(f"Unsupported OS: {OS_TYPE}")

# --- Auto-Find Pico Serial Port ---
def find_pico_port():
    for port in serial.tools.list_ports.comports():
        # Raspberry Pi VID is 0x2E8A
        if port.vid == 0x2E8A or "ACM" in port.device or "usbmodem" in port.device:
            return port.device
    return None

port_name = find_pico_port()
if not port_name:
    print("Pico not found. Check USB connection.")
    exit(1)

ser = serial.Serial(port_name, 115200, timeout=0.05)
print(f"Connected to Pico on {port_name} ({OS_TYPE})")

# Flag to prevent feedback loops when Pico updates the OS
ignore_next_os_change = False

def serial_listen_thread():
    global ignore_next_os_change
    while True:
        if ser.in_waiting:
            try:
                line = ser.readline().decode('utf-8').strip()
                if line.isdigit():
                    pico_vol = max(0, min(100, int(line)))
                    ignore_next_os_change = True
                    set_os_volume(pico_vol)
            except Exception:
                pass
        time.sleep(0.01)

threading.Thread(target=serial_listen_thread, daemon=True).start()

last_os_vol = get_os_volume()
ser.write(f"{last_os_vol}\n".encode('utf-8'))  # Sync slider on startup

try:
    while True:
        current_os_vol = get_os_volume()
        if current_os_vol != last_os_vol:
            if ignore_next_os_change:
                ignore_next_os_change = False
            else:
                ser.write(f"{current_os_vol}\n".encode('utf-8'))
            last_os_vol = current_os_vol
        time.sleep(0.05)  # 20Hz polling
except KeyboardInterrupt:
    ser.close()
