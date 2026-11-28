# One-Pico slot machine (reels + lights)

This is the recommended build: one Raspberry Pi Pico runs the 3 servo reels **and** the LED light show from a single `main.py`.
The lights follow the game on their own: spin show when START is pressed, a white flash as each reel stops,
the jackpot show on a payout, calm idle lights after a spin, and attract mode when nobody has played for 45 s.

The standalone versions in [`../reels`](../reels) and [`../lights`](../lights) still work if you ever want two boards.

## Wiring

All pins live in the `PINS = {...}` block at the top of `main.py`, and the app's **Pin map** can change them
(saved on the Pico as `pins.json`). Defaults:

| From | To (on the Pico / Waveshare RP2040) |
|---|---|
| Servo 1 / 2 / 3 orange (signal) | **GP0 / GP1 / GP2** |
| BET button (your old START) | **GP6** and G |
| STOP reel 1 / 2 / 3 (skill-stop) buttons | **GP7 / GP8 / GP9** and G |
| CASH OUT button (your old PAYOUT) | **GP10** and G |
| Hopper / novelty motor driver (optional) | **GP11** → MOSFET gate (10 k pull-down) or relay module IN |
| **New:** spin LEVER microswitch (optional) | **GP3** and G |
| **New:** MAX BET button (optional) | **GP4** and G |
| **New:** RESET / door-key switch (optional) | **GP5** and G |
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
- `NUM_LEDS`: number of LEDs (default 100). Easier: set it from the app's **LED count** box, which the Pico remembers in `leds.txt`. **Show ruler** helps you count.
- `BRIGHTNESS`: 0.0 to 1.0 cap (default 0.35).
- Payout: `PAYOUT_ENABLED`, `PAYOUT_BUTTON_PIN`, `PAYOUT_ON_LINE_UP` (180° servos only), `PAYOUT_OUT_PIN`, `PAYOUT_OUT_MS`.
- Reel feel: `SPIN_OFFSET_US` (speed, default 450), `WINDUP_MS`, `SPINUP_MS`, `SLOWDOWN_MS` (60 ms snap stop), `BOUNCE_MS`.
- Other reel tuning (`SPIN_OFFSET_US`, `NEUTRAL_US`, `SLOWDOWN_MS`…) and light timings are the same as in the two original projects.

## Pachislo game (stand-alone mode)

When the app isn't connected (no command for 8 s) the cabinet plays a skill-stop game by itself, modelled on a Japanese
pachislo machine. Credits are pretend play tokens: no money goes in or out, it's a decorative novelty.

1. **Attract:** pachislo attract lights until someone presses BET.
2. **BET** drops in a play token and bets 1, 2, 3 (bet lamps fill a third of the strip each). **MAX BET** bets 3 at once.
3. **LEVER** spins all three reels with the spin-chase lights. No lever wired? Hold BET for 0.7 s, or press BET again at 3.
4. **STOP 1/2/3** halt each reel (after 0.4 s). Reels left spinning stop themselves after 30 s.
5. Like a real machine the result is drawn at the lever pull. With 180° servos the reels "slip" onto it (7-7-7 big,
   BAR-BAR-BAR regular, BELL-BELL-BELL win). With 360° servos the lights tell you:
   **win** = white strobe then gold, **regular bonus** = blue wipe (+15 and 4 bonus games), **big bonus** = rainbow
   jackpot (+30 and 8 bonus games), **loss** = short red fade. Two reels down on a bonus (and now and then on a loss)
   plays the red/gold **reach** heartbeat.
6. **CASH OUT** empties the meter with the payout wiggle, jackpot lights and motor pulse. The meter holds 50; more
   pulses the "hopper" motor. **RESET** (door key) clears everything; hold it 3 s to step the odds level 1-6.

`mode auto` (default) / `mode app` / `mode pachislo` choose who owns the buttons. Tuning is in the PACHISLO block:
`ODDS`, `PAY_*`, `REG_GAMES`, `BIG_GAMES`, `HOLD_TO_SPIN_MS`, `MIN_SPIN_MS`, `AUTO_STOP_MS`.

## Custom light patterns

The app's **New light pattern** editor (live preview, 9 animations, speed, 3 colours) sends presets to the Pico, which
keeps them in `presets.json`. **Use for…** puts a preset on any game moment (attract, idle, bet, spin, reach, win, reg,
big, bonus, loss) instead of the built-in show.

## Control from the phone

The **Pico Slot** app has buttons for all of this. You can also type these into Thonny's shell or Pico Flasher's **Send** box
while it runs. The cabinet buttons keep working at the same time.

| Command | Does |
|---|---|
| `spin` | every stopped reel starts (same as the cabinet START button; `start` also works) |
| `stop` | every reel stops (`stopall` also works) |
| `spin1`, `spin2`, `spin3` | start just that reel (`start1`..`start3` also work) |
| `stop1`, `stop2`, `stop3` | stop just that reel, same as the cabinet STOP buttons |
| `speed 60` | spin speed in percent (1-100), changes live, even mid-spin |
| `payout` | the just-for-fun payout (wiggle + jackpot lights + motor) |
| `show rainbow` / `marquee` / `comet` / `twinkle` / `breathe` | pick the attract light show |
| `show auto` | cycle through all attract shows again |
| `brightness 0.5` | change brightness until the next power-up |
| `coin`, `win`, `bigwin`, `jackpot`, `attract`, `next`, `idle` | play any light show by hand |
| `leds 230` | how many LEDs your strip has; saved on the Pico (`leds.txt`) so it survives power-off |
| `ruler` | LED ruler for 30 s: every 10th LED red, 50th blue, 100th green; the last lit one is your count (`ruler off` ends it) |
| `ping`, `status` | the Pico answers `HELLO picoslot 4 ...` and its reel state |
| `show attract` / `chase` / `strobe` / `jackpot` / `bonus` / `reels` | the new pachislo light shows |
| `reach`, `reg`, `big`, `bonus`, `loss` | play those game light shows by hand |
| `mode auto` / `app` / `pachislo` | who owns the cabinet buttons |
| `bet`, `maxbet`, `lever`, `cashout`, `reset`, `odds 4`, `game` | pachislo buttons from the phone; `game` prints `GAME state credits bet games bonus odds mode` |
| `pins` / `pinmap lever=12 reset=none` / `pinmap default` | show or change the pin map (saved, then the Pico restarts) |
| `preset save NAME TYPE SPEED c1 c2 c3`, `preset try ...`, `preset play NAME`, `preset use SLOT NAME`, `preset del NAME`, `preset list` | custom light patterns (TYPE: solid breathe chase comet strobe rainbow sparkle wipe gradient; colours as `ff8800`) |

Every command gets an answer: `ok <command>`, or `error ...` if it wasn't understood. Whenever a reel starts or stops
(from the app or a cabinet button) the Pico prints `REELS 1 0 1 SPEED 60` (1 = spinning), which the app uses for its
Spinning / Stopped indicators.

**Speed:** 360° servos only change speed close to their stop point and are flat out by roughly 200-250 µs, so the percent
is mapped on a curve (`SLOWEST_US` at 1%, `SPIN_OFFSET_US` at 100%). 50% is a clearly slower reel. Old-style
`speed 450` (a pulse offset) is still accepted.

The payout and the pachislo credits are novelty effects only: no real gambling or money.

## Status

Simulated on a computer (buttons, commands, line-up payout, light state changes and LED values all checked; the pachislo
game, presets and pin map too). The pachislo mode, new shows, presets and pin map have not run on real hardware yet.
The reels part is the same code you already ran on your servos.
