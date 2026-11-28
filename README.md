# Slot machine (Raspberry Pi Pico)

**Recommended: [`combined/`](combined/)** runs everything on **one Pico** (reels + lights in one `main.py`, with phone control over USB).

The two original projects are still here as standalone versions:

| Folder | What it does | Board | Language |
|---|---|---|---|
| [`reels/`](reels/) | 3 servo reels: one START button, a STOP button per reel | RP2040 Pico clone + 3x MG90S | MicroPython (`main.py`) |
| [`lights/`](lights/) | LED strip light show with attract mode, reacting to coin / spin / win / jackpot / door / tilt | Raspberry Pi Pico + WS2812B strip | MicroPython (`pico/main.py`), optional Arduino Uno input bridge |

Includes a **novelty, just-for-fun payout effect** (no real gambling or money): a PAYOUT button, or all reels lining up, makes the reels wiggle, plays the jackpot light show and can run a small candy/token motor. See [`reels/README.md`](reels/README.md#just-for-fun-payout).

Each folder has its own README (wiring, setup) and HANDOFF (full design notes and status).
Nothing has been tested on real hardware yet.

## Loading code from a phone with Pico Flasher

[Pico Flasher](https://github.com/joeywbarker/picoflasher) can do all of this from an Android phone over USB-C:

1. **Install MicroPython** on each Pico (Pico Flasher → Code → Get MicroPython, then flash the `.uf2`),
   or flash a prebuilt one-file firmware from `reels/` (`slot-reels-360-servos.uf2` or `slot-reels-180-servos.uf2`).
2. In Pico Flasher's editor, tap **GitHub**, set this repo, and open `combined/main.py` (or `reels/main.py` / `lights/pico/main.py` for two boards).
3. Tap **Run** to try it, or **Save to board** to make it start at power-up.
   For the reels, type `start`, `stop1`-`stop3` or `payout` into **Send**. For the lights, type event words (`coin`, `spin`, `win`, `jackpot`, `door`, `door_end`…) into **Send** to test patterns.

`.github/workflows/compile.yml` is the same cloud compile workflow as in Pico Flasher, for any Arduino sketches added here.

## Pins

- One-Pico build: servos GP0 / GP2 / GP4 (separate PWM slices), lever GP3, MAX BET GP1, RESET GP5, BET GP6, STOP GP7-GP9, CASH OUT GP10, payout motor GP11, sound out GP14 (straight to the cabinet amp's L input, Pico GND to its input ground), LED data GP15. Saved settings live in `config.json`.
- Two-Pico build: reels on GP0-GP2 (reels/main.py) plus lights signal GP12; lights LED data GP0. Link reels GP12 to lights GP6 and join grounds.
- Lights: LED data GP0, Uno serial in GP1, machine inputs GP2-GP8.

## Pico Slot phone app

[`android/`](android/) is the service console for the one-Pico build, in three tabs: **Bench & Play** (SPIN ALL / STOP ALL /
STOP 1-3, light presets, brightness, mode), **Calibration** (servo trims with JOG, pin mapper, LED count, Save to Pico Flash,
profiles) and **Diagnostics** (button monitor, LED strip tests, Reboot to BOOTSEL & Open Pico Flasher, install of
`combined/main.py`, serial console). It speaks the newline protocol described in [`combined/README.md`](combined/README.md).
Download the newest `PicoSlot-v1.0.N.apk` from [Releases](https://github.com/joeywbarker/pico-Slotmachine/releases/latest).
Updates install over the previous version.
