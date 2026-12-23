"""Fader direction in firmware/main.py, run on the desktop with fake hardware."""

import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"


@pytest.fixture(params=[False, True], ids=["normal", "reversed"])
def fw(request, monkeypatch):
    config = {}
    source = (FIRMWARE / "config.py").read_text()
    # Desktop Python has no sys.implementation._machine.
    source = source.replace("sys.implementation._machine", "'test board'")
    exec(source, config)
    config["FADER_REVERSED"] = request.param
    fake_config = type(sys)("config")
    fake_config.__dict__.update({k: v for k, v in config.items() if k.isupper()})
    monkeypatch.setitem(sys.modules, "config", fake_config)
    for name in ("machine", "touch", "board"):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setattr(time, "ticks_ms", lambda: 0, raising=False)
    monkeypatch.setattr(time, "ticks_diff", lambda a, b: a - b, raising=False)
    # Drop the trailing try/finally that starts the endless main loop.
    code = (FIRMWARE / "main.py").read_text().rsplit("\ntry:\n    main()", 1)[0]
    ns = {}
    exec(code, ns)
    return ns


def test_ends(fw):
    low, high = (100, 0) if fw["FADER_REVERSED"] else (0, 100)
    assert fw["adc_to_vol"](0) == low
    assert fw["adc_to_vol"](65535) == high


def test_commanded_position_reads_back_as_same_volume(fw):
    for vol in range(101):
        assert fw["adc_to_vol"](fw["vol_to_adc"](vol)) == vol


def test_reports_follow_fader_and_keep_hysteresis(fw, capsys):
    fw["read_pos"] = lambda samples=8: fw["vol_to_adc"](30)
    slider = fw["Slider"]()
    slider._report(0, force=True)
    slider._report(0, force=True)  # unchanged: silent
    step = fw["vol_to_adc"](31) - fw["vol_to_adc"](30)
    slider.pos = fw["vol_to_adc"](30) + int(step * 0.6)  # inside hysteresis
    slider._report(0, force=True)
    slider.pos = fw["vol_to_adc"](31)
    slider._report(0, force=True)
    assert capsys.readouterr().out.split() == ["30", "31"]
