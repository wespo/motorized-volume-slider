"""Unit tests for VolumeSync with fake audio and a fake clock (no hardware)."""

from host_sync import USER_HOLD_S, VolumeSync


class FakeAudio:
    def __init__(self, vol, quantum=1):
        self.vol = vol
        self.quantum = quantum  # simulate devices with coarse volume steps
        self.sets = []

    def get(self):
        return self.vol

    def set(self, v):
        self.sets.append(v)
        self.vol = round(v / self.quantum) * self.quantum


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make(vol=50, quantum=1):
    audio, clock, sent = FakeAudio(vol, quantum), Clock(), []
    sync = VolumeSync(audio, sent.append, clock)
    return sync, audio, clock, sent


def test_startup_sends_os_volume():
    sync, _, _, sent = make(vol=42)
    sync.start()
    assert sent == [42]


def test_os_change_is_sent_to_slider():
    sync, audio, clock, sent = make()
    sync.start()
    audio.vol = 70  # keyboard volume key
    clock.t += 1
    sync.tick()
    assert sent == [50, 70]


def test_fast_slide_applies_only_latest_value():
    sync, audio, clock, sent = make()
    sync.start()
    for v in range(51, 80):  # 29 reports arrive between two ticks
        sync.on_slider(v)
    sync.tick()
    assert audio.sets == [79]


def test_slider_moves_are_never_echoed_back():
    sync, audio, clock, sent = make()
    sync.start()
    for v in (55, 60, 65, 70):
        sync.on_slider(v)
        sync.tick()
        clock.t += 0.04
        sync.tick()
    clock.t += 5
    sync.tick()
    assert sent == [50]  # only the startup sync


def test_quantized_device_does_not_cause_echo():
    sync, audio, clock, sent = make(vol=50, quantum=6)  # e.g. 16-step devices
    sync.start()
    sync.on_slider(37)  # device stores 36
    sync.tick()
    clock.t += 5
    sync.tick()
    assert audio.vol == 36
    assert sent == [50]


def test_external_change_during_slide_is_held_back():
    sync, audio, clock, sent = make()
    sync.start()
    sync.on_slider(60)
    sync.tick()
    clock.t += USER_HOLD_S / 2
    audio.vol = 20  # something else changes volume while the user holds the knob
    sync.tick()
    assert sent == [50]  # don't yank the fader out of the user's hand
    # Once the user lets go, the slider catches up to the OS.
    clock.t += USER_HOLD_S
    sync.tick()
    assert sent == [50, 20]
