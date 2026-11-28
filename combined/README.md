# One-Pico slot machine (reels + lights)

This is the recommended build: one Raspberry Pi Pico runs the 3 servo reels **and** the LED light show from a single `main.py`.
The lights follow the game on their own: spin show when START is pressed, a white flash as each reel stops,
the jackpot show on a payout, calm idle lights after a spin, and attract mode when nobody has played for 45 s.

The standalone versions in [`../reels`](../reels) and [`../lights`](../lights) still work if you ever want two boards.

## Wiring

| From | To (on the Pico) |
|---|---|
| Servo 1 / 2 / 3 orange (signal) | **GP0 / GP1 / GP2** |
| START button | **GP6** and G |
| STOP reel 1 / 2 / 3 buttons | **GP7 / GP8 / GP9** and G |
| PAYOUT button (optional) | **GP10** and G |
| Novelty motor driver (optional) | **GP11** → MOSFET gate (10 k pull-down) or relay module IN |
| LED strip DIN | **GP15** → 74AHCT125 level shifter → 330 Ω → strip DIN (a short wire straight from GP15 often works for a bench test) |
| Servo red (+) and LED strip 5V | **+5V of the separate supply**, never the Pico's 3V3 |
| Servo brown (−), LED strip GND, supply − | joined together and to a Pico **G** pin |

Only the LED data moved (GP0 → GP15); the reels wiring is the same as the reels project you already tested.

**Power:** one 5 V supply can feed both. 100 LEDs at the 35% brightness cap draw about 2 A and three MG90S servos can spike past 1 A,
so use **5 V, 6 A or more**, with a 1000 µF capacitor at the strip input and a 470-1000 µF capacitor across the servo rail.
Inject power at both ends of a long strip.

## Load it

With Pico Flasher on your phone: **</> Code → MicroPython live → GitHub → Open a file → `combined/main.py` → Save to board.**
(Install MicroPython first if the Pico doesn't have it: **Get MicroPython**, then flash the Raspberry Pi Pico `.uf2`.)
Or with Thonny: open `combined/main.py` and save it to the Pico as `main.py`.

## Settings (top of the file)

- `SERVO_MODE`: `"continuous"` (360° servos, what you tested) or `"positional"` (180°).
- `NUM_LEDS`: number of LEDs. Set `COUNT_TEST = True` once to show the counting ruler at power-up, then back to `False`.
- `BRIGHTNESS`: 0.0 to 1.0 cap (default 0.35).
- Payout: `PAYOUT_ENABLED`, `PAYOUT_BUTTON_PIN`, `PAYOUT_ON_LINE_UP` (180° servos only), `PAYOUT_OUT_PIN`, `PAYOUT_OUT_MS`.
- Reel feel: `SPIN_OFFSET_US` (speed, default 450), `WINDUP_MS`, `SPINUP_MS`, `SLOWDOWN_MS` (60 ms snap stop), `BOUNCE_MS`.
- Other reel tuning (`SPIN_OFFSET_US`, `NEUTRAL_US`, `SLOWDOWN_MS`…) and light timings are the same as in the two original projects.

## Control from the phone

Type these into Pico Flasher's **Send** box (or Thonny's shell) while it runs:

| Command | Does |
|---|---|
| `start`, `stop1`, `stop2`, `stop3` | spin and stop reels, same as the buttons |
| `payout` | the just-for-fun payout (wiggle + jackpot lights + motor) |
| `show rainbow` / `marquee` / `comet` / `twinkle` / `breathe` | pick the attract light show |
| `show auto` | cycle through all attract shows again |
| `speed 450` | reel spin speed, live (360 servos: pulse offset, ~400-500 is full speed) |
| `brightness 0.5` | change brightness until the next power-up |
| `coin`, `win`, `bigwin`, `jackpot`, `attract`, `next`, `idle` | play any light show by hand |

The payout is a novelty effect only: no real gambling, money, credits or odds.

## Status

Simulated on a computer (buttons, commands, line-up payout, light state changes and LED values all checked). Not run on real hardware yet.
The reels part is the same code you already ran on your servos.
