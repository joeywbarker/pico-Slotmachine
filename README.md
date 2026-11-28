# Slot machine (Raspberry Pi Pico)

Two Pico boards that work together in one slot machine:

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
2. In Pico Flasher's editor, tap **GitHub**, set this repo, and open `reels/main.py` or `lights/pico/main.py`.
3. Tap **Run** to try it, or **Save to board** to make it start at power-up.
   For the reels, type `start`, `stop1`-`stop3` or `payout` into **Send**. For the lights, type event words (`coin`, `spin`, `win`, `jackpot`, `door`, `door_end`…) into **Send** to test patterns.

`.github/workflows/compile.yml` is the same cloud compile workflow as in Pico Flasher, for any Arduino sketches added here.

## Pins

The two boards use separate Picos (both use GP0), so there are no pin conflicts:

- Reels: servos GP0-GP2, START GP6, STOP GP7-GP9, PAYOUT button GP10, payout motor GP11, lights signal GP12.
- Link: reels GP12 to lights GP6 (jackpot input), and join the two boards' grounds.
- Lights: LED data GP0, Uno serial in GP1, machine inputs GP2-GP8.
