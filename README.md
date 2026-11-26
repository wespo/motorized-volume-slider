# Motorized Volume Slider

A motorized fader on a Raspberry Pi Pico 2 W that stays in sync with your computer's master volume:
move the fader and the OS volume follows; change the volume from the keyboard and the fader moves.

See [CONTEXT.md](CONTEXT.md) for wiring, protocol, and design details.

## Quick start

1. **Flash MicroPython** (v1.29+, `RPI_PICO2_W` build) onto the Pico.
2. **Open this folder in VS Code** with the MicroPico extension. Only `firmware/` is uploaded to the board.
3. **Bring up the hardware** with `firmware/bringup.py` (pot first, then motor) and copy the results into `firmware/config.py`.
4. **Upload the firmware:** MicroPico → *Upload project to Pico*, then reset the board.
5. **Run the host daemon** (disconnect MicroPico first — only one program can use the serial port):

   ```bash
   cd host
   uv run host_sync.py -v
   ```

## Safety

The fader motor is rated **10 V** and the DRV8833 tops out at **10.8 V**. Use a supply of 10 V or less
for `VM`, tie its ground to the Pico's ground, and never connect the pot track to anything but 3V3.
