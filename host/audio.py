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

    def _muted(self, dev):
        """Output mute flag, or None if the device has no mute control."""
        ct = self._ct
        val, size = ct.c_uint32(), ct.c_uint32(4)
        addr = self._addr("mute", "outp")  # kAudioDevicePropertyMute
        err = self._ca.AudioObjectGetPropertyData(
            dev, ct.byref(addr), 0, None, ct.byref(size), ct.byref(val))
        return None if err else bool(val.value)

    def _set_mute(self, dev, muted):
        ct = self._ct
        val = ct.c_uint32(1 if muted else 0)
        addr = self._addr("mute", "outp")
        self._ca.AudioObjectSetPropertyData(dev, ct.byref(addr), 0, None, 4, ct.byref(val))
        # Errors ignored: devices without a mute control just use the volume.

    def get(self):
        """Volume 0-100; a muted output reads as 0 so the fader drops to 0."""
        ct = self._ct
        dev = self._device()
        if self._muted(dev):
            return 0
        vol, size = ct.c_float(), ct.c_uint32(4)
        addr = self._addr("vmvc", "outp")  # VirtualMainVolume, output scope
        err = self._ca.AudioObjectGetPropertyData(
            dev, ct.byref(addr), 0, None, ct.byref(size), ct.byref(vol))
        if err:
            raise OSError(f"CoreAudio: output device has no volume control (err {err})")
        return round(vol.value * 100)

    def set(self, percent):
        """Set volume; like the macOS slider, 0 mutes and anything above unmutes.

        Without the unmute, dragging the OS slider to 0 (which also sets the
        mute flag) left the output muted while the fader brought volume back up.
        """
        ct = self._ct
        dev = self._device()
        percent = max(0, min(100, percent))
        vol = ct.c_float(percent / 100)
        addr = self._addr("vmvc", "outp")
        err = self._ca.AudioObjectSetPropertyData(dev, ct.byref(addr), 0, None, 4, ct.byref(vol))
        if err:
            raise OSError(f"CoreAudio: could not set volume (err {err})")
        muted = self._muted(dev)
        if muted is not None and muted != (percent == 0):
            self._set_mute(dev, percent == 0)


class PulseAudio:
    """PulseAudio / PipeWire (pipewire-pulse) via pulsectl. Untested so far."""

    def __init__(self):
        import pulsectl

        self._pulse = pulsectl.Pulse("pico-volume-slider")

    def _sink(self):
        name = self._pulse.server_info().default_sink_name
        return self._pulse.get_sink_by_name(name)

    def get(self):
        sink = self._sink()
        if sink.mute:
            return 0  # muted reads as 0, same as MacAudio
        return round(self._pulse.volume_get_all_chans(sink) * 100)

    def set(self, percent):
        percent = max(0, min(100, percent))
        sink = self._sink()
        self._pulse.volume_set_all_chans(sink, percent / 100)
        if bool(sink.mute) != (percent == 0):
            self._pulse.mute(sink, percent == 0)


def default_backend():
    system = platform.system()
    if system == "Darwin":
        return MacAudio()
    if system == "Linux":
        return PulseAudio()
    raise RuntimeError(f"Unsupported OS: {system}")
