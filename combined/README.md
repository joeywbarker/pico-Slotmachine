# One-Pico slot machine (reels + lights)

This is the recommended build: one Raspberry Pi Pico runs the 3 servo reels **and** the LED light show from a single `main.py`.
The lights follow the game on their own: spin show when START is pressed, a white flash as each reel stops,
the jackpot show on a payout, calm idle lights after a spin, and attract mode when nobody has played for 45 s.

The standalone versions in [`../reels`](../reels) and [`../lights`](../lights) still work if you ever want two boards.

## Wiring

Default pins are in the `DEFAULT_PINS` block at the top of `main.py`. The app's **Calibration & Pinout** tab
changes them live, and **Save to Pico Flash** keeps them in `config.json`. The three servos must sit on different
RP2040 PWM slices (slice = GP ÷ 2, so GP0+GP1 or GP2+GP3 are refused), and GP23-GP25 can't be used. Defaults:

| From | To (on the Pico / Waveshare RP2040) |
|---|---|
| Servo 1 / 2 / 3 orange (signal) | **GP0 / GP2 / GP4** (PWM slices 0, 1, 2) |
| BET button (your old START) | **GP6** and G |
| STOP reel 1 / 2 / 3 (skill-stop) buttons | **GP7 / GP8 / GP9** and G |
| CASH OUT button (your old PAYOUT) | **GP10** and G |
| Hopper / novelty motor driver (optional) | **GP11** → MOSFET gate (10 k pull-down) or relay module IN |
| Spin LEVER / spin button (`BS`) | **GP3** and G |
| MAX BET button | **GP1** and G |
| RESET / door-key switch | **GP5** and G |
| Sound out (`AUD`) | **GP14** → 4.7 kΩ → amp L input (1 kΩ and 10 nF from L to GND), see *Cabinet sound* below |
| Volume + / − (`VOLUP`, `VOLDN`) | **GP12** / **GP13**, each a button to GND (firmware 2.1.4) |
| Volume knob (`KNOB`) | optional: 10k-50k pot, ends to 3V3 and GND, wiper to **GP26, GP27 or GP28**. Set it in the app's pin mapper (off by default) |
| LED strip DIN | **GP15** → 74AHCT125 level shifter → 330 Ω → strip DIN (a short wire straight from GP15 often works for a bench test) |
| Servo red (+) and LED strip 5V | **+5V of the separate supply**, never the Pico's 3V3 |
| Servo brown (−), LED strip GND, supply − | joined together and to a Pico **G** pin |

**Moved in firmware 2.0.0:** servo 2 GP1 → GP2, servo 3 GP2 → GP4, MAX BET GP4 → GP1, so no two servos share a PWM slice.
If the Pico still has an old `pins.json` with servos on GP0/GP1/GP2, it is refused at boot and these defaults are used.

**Power:** one 5 V supply can feed both. 100 LEDs at the 35% brightness cap draw about 2 A and three MG90S servos can spike past 1 A,
so use **5 V, 6 A or more**, with a 1000 µF capacitor at the strip input and a 470-1000 µF capacitor across the servo rail.
Inject power at both ends of a long strip.

## Cabinet sound

The sound effects come out of the **cabinet speaker**, not the phone. `sound.py` plays the clips in `sfx/` (22.05 kHz mono
16-bit WAV since firmware 2.3.0, 22 clips, 950 KB on the Pico's flash; made by `tools/make_sfx.py`) as PWM audio on one
pin: a 122 kHz PWM carrier with 1024 levels, fed by DMA at a fixed 22050 levels a second (any clip rate is resampled,
at any pitch: the bet coins, reel stops and coin tally are short clips played rising), so the reels, buttons and LEDs never wait on it. A filter turns it into a normal
line-level signal for the amp. This cabinet has an XH-A232 stereo class-D board (TPA3110 type) on 12 V from an
MT3608 boost converter. A plain PWM tone from GP14 through about 600 Ω has played through it on the real cabinet.

**Sound editor (firmware 2.2.0):** each game moment (named after its built-in clip, e.g. `coin_drop`,
`jackpot_siren`) plays the clip that `sounds.json` on the Pico maps it to, or its built-in clip when it has no entry
(`""` = silent). Your own clips are `sfx/c_<name>.wav` in the same 16 kHz mono 16-bit format (older 8 kHz ones still play). The phone app's
**Sounds** tab converts and trims them, copies them over, and sets the map with `SND:MAP:<event>:<clip|->`. A clip
that is missing when the Pico starts is dropped from the map, so that moment falls back to its built-in sound.
Install controller never deletes your clips or `sounds.json`.

**As wired now:** GP14 through ~600 Ω (or a straight wire) to the amp's **L input**, Pico GND to the **middle (ground)**
input pin. The amp is very loud, so the firmware volume starts at 2 of 10.

```
GP14 ───────────────► amp L input
Pico GND ───────────► amp input ground (middle pin)
12 V adapter ───────► amp VCC / GND          speaker ──► L+ and L− only
```

- **Carrier (firmware 2.1.3):** with the RC filter (GP14 → ~600 Ω → amp L, 22 nF from L to G) the **122 kHz**
  carrier (10-bit) sounded clearest on the cabinet, so it's the default. Without the filter a class-D amp like the
  XH-A232 (~300 kHz clock) can beat against it and whistle; 488 kHz (`SND:PWM:8`) avoids that. The pin sits at
  **0 V with no carrier at all** when nothing has played for 8 s, and eases up and down over 64 ms, so there's no thump.
- **Smoothing (2.1.3):** 8 kHz clips are output at 16 kHz, with every other level the average of two samples.
  16 kHz (and 22 kHz) clips play 1:1 (2.2.4). With 16 kHz clips use **one** 22 nF cap from L to G (~12 kHz low-pass
  with the ~600 ohm resistor); three in parallel (~4 kHz) would cut off the extra treble again. Use and a 470 µF cap across the amp's 12 V input if the boost module adds crackle.
- The pin still swings the full 3.3 V, so the **volume starts at 2 of 10** (a saved 2.1.0 volume is capped to 2
  once). Turn it up a step at a time on the app's Cabinet sound card.
- **Never tie L− or R− to ground** (or to each other): a class-D (BTL) output has no ground side, and shorting it
  can kill the amp. The speaker goes across L+ and L− only.
- Want both channels? Wire R input to the same pin as L input.
- The sound pin must not share a PWM slice with a servo (GP14 is slice 7; the servos use 0-2). `Not used` turns sound off.

**Better, when you have the parts** (cleaner sound, less hiss, less chance of a whine): put a 4.7 kΩ resistor in
the GP14 wire, and a 1 kΩ resistor and a 10 nF capacitor each from the L input to ground. That brings the level down
to about 0.6 V and filters out the carrier. Then the volume can go higher.

```
GP14 ──[ 4.7 kΩ ]──┬──────────┬──────► amp L input
                [ 1 kΩ ]   [ 10 nF ]
Pico GND ──────────┴──────────┴──────► amp input ground
```

Which clip plays when (only one plays at a time; a higher-priority clip cuts off a lower one, results wait for the
reel-stop click):

| Event | Clip |
|---|---|
| BET from a free token / from the credit meter / MAX BET | `coin_drop` / `coin_clink2` / `coin_rattle` |
| Lever with no bet | `error_beep` (also every `ERR:` reply) |
| Lever (spin) | `reel_start`, then `reel_tick` looping while reels spin |
| STOP 1 / 2 / 3 | `reel_stop_1` / `reel_stop_2` / `reel_stop_3` (`reel_tick2` on the last reel of a "reach") |
| All reels stopped in Diagnostic Mode | `reels_stopped` |
| Loss / near miss (reach, or two the same on the line) | `loss_tone` / `near_miss` |
| Win / bonus-game win | `small_win` / `payout_chime` |
| REGULAR bonus / BIG bonus | `bonus_fanfare` / `jackpot_siren` |
| CASH OUT, payout show, hopper | `payout_shower` |
| RESET key, odds change, volume change | `button_click` |
| Idle in attract | `attract_loop` 5 s after power-up, then every 2 minutes (`ATTRACT_SOUND_MS`, 0 = never) |

Protocol: `SND:ON`, `SND:OFF`, `SND:VOL:<0-10>`, `SND:TEST:<clip>`, `SND:STOP`, `SND:PWM:<8|9|10>`; `GET:STATE` adds
`SND=<0|1>,VOL=<0-10>,AUDIO=<OK|OFF|NOPIN|NOFILES>,PWM=<8|9|10>`. On/off and volume are saved with the other settings by `CFG:SAVE`.

## Load it

With Pico Flasher on your phone: **</> Code → MicroPython live → GitHub → Open a file → `combined/main.py` → Save to board.**
(Install MicroPython first if the Pico doesn't have it: **Get MicroPython**, then flash the Raspberry Pi Pico `.uf2`.)
Or with Thonny: open `combined/main.py` and save it to the Pico as `main.py`.

## Saved settings (`config.json`)

At power-up the Pico reads `config.json` (magic `PSLT`, version 1, checksum). If it's missing or damaged it uses the
defaults (and, the first time, your old `leds.txt` / `pins.json` values), then starts Standalone at once. Nothing waits
for USB. The file holds `led_count` (1-300, default 200), `max_brightness` (0-255 cap, default 100 ≈ 40%),
`preset_id` (attract show), `servo_trims` (min / max / stop pulse in µs per reel) and `pin_map`. Changes from the app
are live straight away but are only written to flash by **Save to Pico Flash** (`CFG:SAVE`) or **Reset Defaults**
(`CFG:RESET`), so the flash isn't worn out by slider drags.

**Servo trims:** 360° servos stop at the *stop* pulse and run full speed at *max* (default 1050 / 1950 / 1500 µs).
If a stopped reel creeps, JOG its stop pulse a few µs at a time until it stays still, then save. 180° servos use
*min* / *max* as 0° / 180°.

Other settings at the top of `main.py`: `SERVO_MODE` (`"continuous"` 360° or `"positional"` 180°), `REEL_DIRECTION`,
payout (`PAYOUT_ENABLED`, `PAYOUT_ON_LINE_UP`, `PAYOUT_OUT_MS`), reel feel (`WINDUP_MS`, `SPINUP_MS`, `SLOWDOWN_MS`,
`BOUNCE_MS`) and light timings.

**LEDs:** the strip is driven by a PIO state machine fed by DMA, so a 200-LED frame goes out in the background and
never holds up the buttons. MicroPython builds without `rp2.DMA` feed the PIO from the CPU, and builds without PIO use
the stock `neopixel` driver.

## Service protocol (Pico Slot app 2.x)

115200 baud, one command per line. Every command gets one reply: `OK:<msg>` or `ERR:<reason>`.

| Command | Reply / does |
|---|---|
| `PING` | `PONG:FW=2.0.0` |
| `GET:STATE` | `STATE:MODE=STANDALONE,LEDS=200,BRI=100,PRESET=auto,PINS=<13>,TRIMS=<9>,UPTIME=<s>,DIRTY=0,SERVO=CONT` |
| `MODE:STANDALONE` / `MODE:DIAG` | DIAG gives the app the reels and reports buttons; it falls back to STANDALONE after 8 s without serial traffic (MicroPython can't see DTR, so silence is the disconnect signal) |
| `SPIN:ALL` / `SPIN:1`..`3`, `STOP:ALL` / `STOP:1`..`3` | reel control (in STANDALONE they play the game: SPIN bets 1 if needed and pulls the lever) |
| `JOG:1:-5` | moves reel 1's stop pulse by -5 µs and holds it there (reel must be stopped) |
| `LED:PRESET:rainbow` | attract show: a built-in name, `auto`, or a custom preset name |
| `LED:BRI:100` | brightness cap 0-255 |
| `LED:TEST:RED` / `GREEN` / `BLUE` / `WALK` / `OFF` | strip test for 60 s (`OFF` = blackout); `LED:PRESET:...` ends it |
| `CFG:LEDS:200` | LED count 1-300 |
| `CFG:PINS:S1=0,S2=2,S3=4,LED=15,B1=7,B2=8,B3=9,BS=3` | any subset, plus `BET`, `MAXBET`, `CASH`, `RST`, `MOTOR` (`-1` = not used). Refuses duplicates (`ERR:DUPLICATE_PIN:GP7`), GP23-25 (`ERR:RESERVED_PIN:GP24`) and servos on one PWM slice (`ERR:PWM_SLICE_SHARED:S1,S2`), then switches pins live |
| `CFG:TRIM:1:1050,1950,1500` | min, max, stop pulse for reel 1 |
| `CFG:SAVE` / `CFG:RESET` | write live settings to flash / factory defaults (and save) |
| `SYS:BOOTSEL` | `OK:REBOOTING_BOOTSEL`, then the Pico reboots into its USB boot drive for Pico Flasher |

`PINS` in STATE are in the order S1 S2 S3 LED B1 B2 B3 BS BET MAXBET CASH RST MOTOR; `TRIMS` are min,max,stop for
reels 1, 2, 3. In DIAG every cabinet button change is sent as `EVT:BTN:<id>:<1 pressed | 0 released>`
(ids B1 B2 B3 BS BET MAXBET CASH RST).

## Pachislo game (stand-alone mode)

At power-up (and 8 s after the app leaves DIAG mode) the cabinet plays a skill-stop game by itself, modelled on a Japanese
pachislo machine. Credits are pretend play tokens: no money goes in or out, it's a decorative novelty.

1. **Attract:** pachislo attract lights until someone presses BET.
2. **BET** drops in a play token and bets 1, 2, 3 (bet lamps fill a third of the strip each). **MAX BET** bets 3 at once.
3. **LEVER** (the spin button) spins all three reels with the spin-chase lights. Nothing else starts a spin, and it
   needs a bet on (since 2.4.0, holding BET or pressing BET again at 3 no longer spins).
4. **STOP 1/2/3** halt each reel (after 0.4 s). Reels left spinning stop themselves after 30 s.
   **Auto stop mode** (app: Bench & Play → *How the reels stop*, or `CFG:STOPMODE:AUTO`, kept by Save to Pico Flash):
   LEVER or MAX BET spins all three and they stop by themselves, like a regular slot machine. Every spin gets a new
   random stop order, random gaps (0.25-1.3 s) and a first stop at the set spin time ±35 % (`CFG:SPINTIME:<ms>`,
   1-10 s, default 3 s). A "reach" holds the last reel 0.8-2.5 s longer. The STOP buttons do nothing in this mode.
5. Like a real machine the result is drawn at the lever pull. With 180° servos the reels "slip" onto it (7-7-7 big,
   BAR-BAR-BAR regular, BELL-BELL-BELL win). With 360° servos the lights tell you:
   **win** = white strobe then gold, **regular bonus** = blue wipe (+15 and 4 bonus games), **big bonus** = rainbow
   jackpot (+30 and 8 bonus games), **loss** = short red fade. Two reels down on a bonus (and now and then on a loss)
   plays the red/gold **reach** heartbeat.
6. **CASH OUT** empties the meter with the payout wiggle, jackpot lights and motor pulse. The meter holds 50; more
   pulses the "hopper" motor. **RESET** (door key) clears everything; hold it 3 s to step the odds level 1-6.

`MODE:STANDALONE` (default) / `MODE:DIAG` choose who owns the buttons (older words: `mode auto` / `app` / `pachislo`). Tuning is in the PACHISLO block:
`ODDS`, `PAY_*`, `REG_GAMES`, `BIG_GAMES`, `HOLD_TO_SPIN_MS`, `MIN_SPIN_MS`, `AUTO_STOP_MS`.

## Custom light patterns

The app's **New light pattern** editor (live preview, 9 animations, speed, 3 colours) sends presets to the Pico, which
keeps them in `presets.json`. **Use for…** puts a preset on any game moment (attract, idle, bet, spin, reach, win, reg,
big, bonus, loss) instead of the built-in show.

## Older lowercase commands

These still work for Thonny's shell, Pico Flasher's **Send** box and Pico Slot app 1.x. The cabinet buttons keep working
at the same time.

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
| `brightness 0.5` | brightness cap as 0-1 (same as `LED:BRI`) |
| `coin`, `win`, `bigwin`, `jackpot`, `attract`, `next`, `idle` | play any light show by hand |
| `leds 230` | how many LEDs your strip has; saved in `config.json` straight away |
| `ruler` | LED ruler for 30 s: every 10th LED red, 50th blue, 100th green; the last lit one is your count (`ruler off` ends it) |
| `ping`, `status` | the Pico answers `HELLO picoslot 5 ...` and its reel state |
| `show attract` / `chase` / `strobe` / `jackpot` / `bonus` / `reels` | the new pachislo light shows |
| `reach`, `reg`, `big`, `bonus`, `loss` | play those game light shows by hand |
| `mode standalone` / `diag` / `auto` / `app` / `pachislo` | who owns the cabinet buttons |
| `bet`, `maxbet`, `lever`, `cashout`, `reset`, `odds 4`, `game` | pachislo buttons from the phone; `game` prints `GAME state credits bet games bonus odds mode` |
| `pins` / `pinmap lever=12 reset=none` / `pinmap default` | show or change the pin map (checked, switched live and saved) |
| `preset save NAME TYPE SPEED c1 c2 c3`, `preset try ...`, `preset play NAME`, `preset use SLOT NAME`, `preset del NAME`, `preset list` | custom light patterns (TYPE: solid breathe chase comet strobe rainbow sparkle wipe gradient; colours as `ff8800`) |

Every command gets an answer: `ok <command>`, or `error ...` if it wasn't understood. Whenever a reel starts or stops
(from the app or a cabinet button) the Pico prints `REELS 1 0 1 SPEED 60` (1 = spinning), which the app uses for its
Spinning / Stopped indicators.

**Speed:** 360° servos only change speed close to their stop point and are flat out by roughly 200-250 µs, so the percent
is mapped on a curve (`SLOWEST_US` at 1%, the reel's max trim at 100%). 50% is a clearly slower reel. Old-style
`speed 450` (a pulse offset) is still accepted.

The payout and the pachislo credits are novelty effects only: no real gambling or money.

## Status

Firmware 2.2.0 adds the sound editor (`sounds.json`, `SND:CLIPS` / `SND:MAPS` / `SND:MAP` / `SND:RESETMAP` /
`SND:DEL`). The map and clip logic was checked on a desktop with fake clips; not yet run on the cabinet.

Firmware 2.1.4 adds cabinet volume buttons (GP12 / GP13) and an optional volume knob on an analog pin. They change the
same volume as the app; the knob only takes over when it's turned. Not yet run on the cabinet.

Firmware 2.1.3: sound plays on the cabinet (2.1.2) but was quiet and hissy. 2.1.3 adds 2x interpolated output and
makes 122 kHz the default carrier. Checked in the desktop simulation; not yet heard on the cabinet.

Firmware 2.1.1: 2.1.0's 122 kHz carrier made a loud squeal through the XH-A232 amp on the real cabinet. 2.1.1 moves
the carrier to 488 kHz, switches it off when idle, and starts at volume 2. Checked in the desktop simulation; not yet
heard on the cabinet.

Firmware 2.1.0 adds cabinet sound. The player (`sound.py`) was checked in a desktop simulation: clips come out
sample-for-sample, priorities, queueing and loops behave, and it starts within 64 ms. It **has not been run on a Pico or
heard through your amp yet**: the PWM/DMA register setup and the amp wiring are the parts to check first.


Firmware 2.0.0 (config.json, service protocol, PWM-slice checks, PIO/DMA LEDs, non-blocking payout wiggle) was checked
in a computer simulation of the Pico: protocol replies, config save/reload/checksum, pin validation, DIAG timeout and
the standalone game. It hasn't run on your cabinet yet; the game, light shows and reel motion code are the versions you
already run.
