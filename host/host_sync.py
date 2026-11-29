"""Keep the OS master volume and the motorized Pico slider in sync.

Run with:  uv run host_sync.py
Close MicroPico's connection in VS Code first; only one program can own the port.
"""

import argparse
import threading
import time

import serial
import serial.tools.list_ports

from audio import default_backend

PICO_VID = 0x2E8A
POLL_INTERVAL_S = 0.02  # 50 Hz OS-volume polling (cheap with CoreAudio)
USER_HOLD_S = 0.5       # After the last slider report, don't push OS changes back


def log(msg):
    """Timestamped, unbuffered: readable in the LaunchAgent log file."""
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


class VolumeSync:
    """Echo-free sync logic, independent of serial and audio details.

    - Slider -> OS: only the newest slider value is applied each tick, so a
      fast slide never builds a backlog.
    - OS -> slider: an OS change is sent only if it was not caused by us
      (we record the read-back value after every set) and the user has not
      touched the slider in the last USER_HOLD_S seconds.
    """

    def __init__(self, audio, send, clock=time.monotonic):
        self.audio = audio
        self.send = send
        self.clock = clock
        self._lock = threading.Lock()
        self._pending = None
        self._last_slider_rx = float("-inf")
        self.known_os = None
        self._unsynced = False  # OS changed while the user held the slider

    def start(self):
        self.known_os = self.audio.get()
        self.send(self.known_os)

    def on_slider(self, vol):
        """Called from the serial reader thread."""
        with self._lock:
            self._pending = vol
            self._last_slider_rx = self.clock()

    def tick(self):
        with self._lock:
            pending, self._pending = self._pending, None
            last_rx = self._last_slider_rx
        if pending is not None:
            self.audio.set(pending)
            self.known_os = self.audio.get()  # devices may quantize; remember what stuck
            return
        current = self.audio.get()
        if current != self.known_os:
            self.known_os = current
            self._unsynced = True
        if self._unsynced and self.clock() - last_rx > USER_HOLD_S:
            self._unsynced = False
            self.send(current)


def find_pico_port():
    for port in serial.tools.list_ports.comports():
        if port.vid == PICO_VID:
            return port.device
    return None


def reader(ser, sync, stop, verbose):
    buf = b""
    try:
        while not stop.is_set():
            buf += ser.read(ser.in_waiting or 1)
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if line.isdigit():
                    if verbose:
                        log(f"<- slider {line}")
                    sync.on_slider(max(0, min(100, int(line))))
                elif line.startswith(">>>"):
                    log("WARNING: Pico is at the REPL prompt, not running main.py. Restart host_sync.")
                elif line and verbose:
                    log(f"pico: {line}")
    except (serial.SerialException, OSError):
        pass
    finally:
        stop.set()


def start_firmware(ser, timeout_s=3.0):
    """(Re)start main.py, whatever state the board was left in.

    Tools like MicroPico and mpremote leave the board at the REPL, where it
    just echoes our numbers back. Ctrl-C stops any running program, Ctrl-B
    leaves raw REPL mode, Ctrl-D soft-reboots, which runs main.py.
    """
    ser.write(b"\x03")
    time.sleep(0.2)
    ser.write(b"\x02\x04")
    end = time.monotonic() + timeout_s
    buf = b""
    while time.monotonic() < end:
        buf += ser.read(ser.in_waiting or 1)
        if b"#ready" in buf:
            return True
    return False


def run_session(port, audio, verbose):
    # exclusive: macOS otherwise lets MicroPico/mpremote/a second copy of this
    # script open the port too, and their traffic collides silently.
    with serial.Serial(port, 115200, timeout=0.1, exclusive=True) as ser:
        log(f"Connected to Pico on {port}")
        if start_firmware(ser):
            log("Firmware running.")
        else:
            log("WARNING: no '#ready' from the Pico. Is the slider firmware (main.py) on the board?")

        def send(vol):
            if verbose:
                log(f"-> slider {vol}")
            ser.write(f"{vol}\n".encode())

        sync = VolumeSync(audio, send)
        stop = threading.Event()
        threading.Thread(target=reader, args=(ser, sync, stop, verbose), daemon=True).start()
        sync.start()
        while not stop.is_set():
            sync.tick()
            time.sleep(POLL_INTERVAL_S)
    log("Pico disconnected.")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", help="serial port (default: auto-detect Pico by USB VID)")
    parser.add_argument("-v", "--verbose", action="store_true", help="log traffic")
    args = parser.parse_args()

    audio = default_backend()
    waiting = False
    try:
        while True:
            port = args.port or find_pico_port()
            if not port:
                if not waiting:
                    log("Waiting for Pico...")
                    waiting = True
                time.sleep(1)
                continue
            waiting = False
            try:
                run_session(port, audio, args.verbose)
            except serial.SerialException as e:
                log(f"Serial error: {e}  (port in use? MicroPico, mpremote, or the LaunchAgent)")
                time.sleep(5)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
