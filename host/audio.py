"""OS master-volume backends. Each exposes get() -> int 0..100 and set(int)."""

import platform


class MacAudio:
    """CoreAudio via ctypes: ~0.1 ms per call (osascript costs ~80 ms).

    Follows the current default output device, so switching to headphones
    or another output works without restarting.
    """

    def __init__(self):
        import ctypes
        import ctypes.util

        self._ct = ctypes
        self._ca = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))

        class Addr(ctypes.Structure):
            _fields_ = [
                ("selector", ctypes.c_uint32),
                ("scope", ctypes.c_uint32),
                ("element", ctypes.c_uint32),
            ]

        self._Addr = Addr
        sig = [ctypes.c_uint32, ctypes.POINTER(Addr), ctypes.c_uint32, ctypes.c_void_p]
        self._ca.AudioObjectGetPropertyData.argtypes = sig + [
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        self._ca.AudioObjectSetPropertyData.argtypes = sig + [
            ctypes.c_uint32, ctypes.c_void_p]
        self.get()  # fail fast if the default device has no volume control

    @staticmethod
    def _fourcc(s):
        return int.from_bytes(s.encode(), "big")

    def _addr(self, sel, scope):
        return self._Addr(self._fourcc(sel), self._fourcc(scope), 0)

    def _device(self):
        ct = self._ct
        dev, size = ct.c_uint32(), ct.c_uint32(4)
        addr = self._addr("dOut", "glob")  # kAudioHardwarePropertyDefaultOutputDevice
        err = self._ca.AudioObjectGetPropertyData(
            1, ct.byref(addr), 0, None, ct.byref(size), ct.byref(dev))
        if err:
            raise OSError(f"CoreAudio: no default output device (err {err})")
        return dev.value

    def get(self):
        ct = self._ct
        vol, size = ct.c_float(), ct.c_uint32(4)
        addr = self._addr("vmvc", "outp")  # VirtualMainVolume, output scope
        err = self._ca.AudioObjectGetPropertyData(
            self._device(), ct.byref(addr), 0, None, ct.byref(size), ct.byref(vol))
        if err:
            raise OSError(f"CoreAudio: output device has no volume control (err {err})")
        return round(vol.value * 100)

    def set(self, percent):
        ct = self._ct
        vol = ct.c_float(max(0, min(100, percent)) / 100)
        addr = self._addr("vmvc", "outp")
        err = self._ca.AudioObjectSetPropertyData(
            self._device(), ct.byref(addr), 0, None, 4, ct.byref(vol))
        if err:
            raise OSError(f"CoreAudio: could not set volume (err {err})")


class PulseAudio:
    """PulseAudio / PipeWire (pipewire-pulse) via pulsectl. Untested so far."""

    def __init__(self):
        import pulsectl

        self._pulse = pulsectl.Pulse("pico-volume-slider")

    def _sink(self):
        name = self._pulse.server_info().default_sink_name
        return self._pulse.get_sink_by_name(name)

    def get(self):
        return round(self._pulse.volume_get_all_chans(self._sink()) * 100)

    def set(self, percent):
        self._pulse.volume_set_all_chans(self._sink(), max(0, min(100, percent)) / 100)


def default_backend():
    system = platform.system()
    if system == "Darwin":
        return MacAudio()
    if system == "Linux":
        return PulseAudio()
    raise RuntimeError(f"Unsupported OS: {system}")
