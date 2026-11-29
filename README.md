# Motorized Volume Slider

A motorized fader on a Raspberry Pi Pico 2 W that stays in sync with your computer's master volume:
move the fader and the OS volume follows; change the volume from the keyboard and the fader moves.

See [CONTEXT.md](CONTEXT.md) for wiring, protocol, and design details.

## Setting up a Mac

Needs [Homebrew](https://brew.sh). The Pico must already have MicroPython (v1.29+, `RPI_PICO2_W` build).

```bash
git clone git@github.com:wespo/motorized-volume-slider.git
cd motorized-volume-slider
scripts/setup.sh --enable-agent                    # Pico already has the firmware
scripts/setup.sh --upload-firmware --enable-agent  # also copy firmware/ to the Pico
```

`setup.sh` installs uv and mpremote, creates the host Python environment, runs the tests, and
(optionally) uploads the firmware and starts background sync. It is safe to re-run.

## Background sync (LaunchAgent)

```bash
scripts/slider-agent.sh enable     # run now and at every login (add -v for a verbose log)
scripts/slider-agent.sh disable    # stop, and don't start at login (e.g. fader unplugged for a while)
scripts/slider-agent.sh status     # running? Pico connected? last log lines
scripts/slider-agent.sh restart    # after pulling code changes
scripts/slider-agent.sh logs       # follow ~/Library/Logs/motorized-volume-slider.log
```

While enabled, the agent waits for the Pico and reconnects automatically when it's plugged in.
It owns the serial port: **disable it before using MicroPico or mpremote**, and enable it afterwards.
(A second `host_sync.py` is refused with a lock error; tools that ignore the lock, like mpremote,
are not — they'd collide with the agent.) If the agent's path changes (repo moved), run `enable` again.

## Firmware development

1. **Open this folder in VS Code** with the MicroPico extension. Only `firmware/` is uploaded to the board.
2. **Bring up the hardware** with `firmware/bringup.py` (pot, touch, then motor) and copy the results into `firmware/config.py`.
3. **Upload the firmware:** `scripts/setup.sh --upload-firmware`, or MicroPico → *Upload project to Pico*.
4. **Run the host in a terminal** to watch traffic (`DEBUG = True` in `config.py` adds `#` state lines):

   ```bash
   scripts/slider-agent.sh disable
   cd host && uv run host_sync.py -v
   ```

## Safety

The fader motor is rated **10 V** and the DRV8833 tops out at **10.8 V**. Use a supply of 10 V or less
for `VM`, tie its ground to the Pico's ground, and never connect the pot track to anything but 3V3.
