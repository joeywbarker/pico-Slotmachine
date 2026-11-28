# 3-reel slot machine: Pico + 3x MG90S

One START button spins all three reels. Each reel has its own STOP button, which stops only that reel while the others keep spinning.

Files:
- `main.py`: the controller. Save it on the Pico as `main.py` and it runs every time the Pico powers up.
- `servo_test.py`: a one-off test that tells you which kind of MG90S you have.
- `wiring.png`: the wiring diagram.

## Important: which MG90S do you have?

The MG90S is sold in two versions that look identical from the outside:

| Version | What it does | Good for spinning reels? |
|---|---|---|
| **180° (positional)**, the most common | Moves to an angle between 0° and 180° and holds it. It **cannot turn round and round**: it has a physical end stop. | Only as a "flicking" reel that jumps between symbols within half a turn. |
| **360° (continuous rotation)** | Ignores angle; the pulse sets speed and direction. 1500 µs = stopped. | Yes. This is the real slot-machine spin. |

Check the box or listing for "360°" or "continuous". If you are not sure, run `servo_test.py` (below): a 360° one keeps turning, a 180° one moves to a spot and holds.

Set the mode at the top of `main.py`:
```python
SERVO_MODE = "continuous"   # 360° servos
SERVO_MODE = "positional"   # 180° servos
```

**Continuous mode:** reels spin and, when you press a STOP, slow down over 0.4 s and stop. A 360° servo has no position sensor, so it stops wherever it happens to be, not lined up on a symbol. If you want it to stop exactly on a symbol, you would need a sensor on each reel (for example a small magnet plus a hall-effect sensor, or a microswitch with a bump per symbol); that can be added later.

**Positional mode:** each reel shows symbols at 0°, 30°, 60°, 90°, 120° and 150°. While "spinning" it rapidly steps back and forth through them, and STOP freezes it exactly on the symbol it is showing. So it always lands lined up, but it can never do a full turn. Put your symbols on a half-disc or a curved strip. You can change the angles in `SYMBOL_ANGLES`.

**Want full spinning but only have 180° servos?** Either buy MG90S 360° versions (cheap, same size) or convert the ones you have to continuous rotation (open the case, cut the end-stop tab off the output gear and replace the potentiometer with two equal resistors or glue it at its centre). Converting is fiddly and permanent; buying 360° ones is easier.

## Wiring

![wiring](wiring.png)

| From | To |
|---|---|
| Servo 1 orange (signal) | GP0 |
| Servo 2 orange (signal) | GP1 |
| Servo 3 orange (signal) | GP2 |
| All servo red (+) | **+5V of a separate supply** |
| All servo brown (−) | GND of that supply |
| GND of that supply | any **G** pin on the Pico (shared ground) |
| START button | GP6 and G |
| STOP reel 1 button | GP7 and G |
| STOP reel 2 button | GP8 and G |
| STOP reel 3 button | GP9 and G |

Notes:
- Each button has two legs: one leg to its GP pin, the other to any G pin. No resistors are needed, because the code turns on the Pico's internal pull-ups.
- The pin numbers are printed on your board (0, 1, 2 … top left; G = ground).
- **Don't power the servos from the Pico's 3V3 pin.** Three MG90S can pull over an amp together when starting, which will reset or damage the Pico. Use a 5V supply of at least 2A: a phone charger with a cut USB cable, a 5V adapter, or 4x AA batteries (about 6V, also fine for MG90S).
- **The grounds must be joined** (supply GND to a Pico G). Without that the servos jitter or ignore the signal.
- The Pico's 3.3V signal is enough to drive MG90S servos.
- Optional: a 470–1000 µF capacitor across the servo 5V and GND rails smooths out start-up current spikes.

If you want different pins, change `SERVO_PINS`, `START_PIN` and `STOP_PINS` at the top of `main.py`.

## Just-for-fun payout

A novelty celebration effect only: no real gambling, money, credits or odds. It fires when:

- you press the **PAYOUT** button (GP10 to G), or
- all three reels stop on the same symbol (**positional / 180° servos only**: a 360° servo can't tell where it stopped, so with those only the button works, unless you add a position sensor per reel later), or
- you type `payout` over USB serial (Thonny, or Pico Flasher's **Send** box).

When it fires:

1. the reels do a one-second wiggle,
2. **GP12** goes LOW for a moment. Wire it to the **lights Pico's GP6** (its jackpot input) and join the two boards' grounds, and the light show plays its jackpot pattern. No optocoupler needed between two Picos.
3. **GP11** switches on for 1.5 s, for a small novelty motor (a candy or token dispenser). **Never connect a motor straight to the pin**: use a logic-level MOSFET (e.g. IRLZ44N) or a relay module, with a flyback diode across the motor and the motor powered from the 5V supply.

| From | To |
|---|---|
| PAYOUT button | GP10 and G |
| GP11 | MOSFET gate (with a 10 k pull-down) or relay module IN |
| GP12 | lights Pico GP6, plus a wire joining both Picos' G |

Settings at the top of `main.py`: `PAYOUT_ENABLED`, `PAYOUT_BUTTON_PIN`, `PAYOUT_ON_LINE_UP`, `PAYOUT_OUT_PIN`, `PAYOUT_OUT_MS`, `LIGHTS_SIGNAL_PIN`, `PAYOUT_WIGGLE`. Set any pin to `None` to leave it unused.

You can also type `start`, `stop1`, `stop2` and `stop3` over USB to test without buttons.

**The prebuilt `.uf2` files don't include the payout yet** (they were built before it was added). Use plain MicroPython plus this `main.py` until they're rebuilt.

## Setup (first time)

### 1. Put MicroPython on the Pico
1. Download the **Raspberry Pi Pico** MicroPython firmware (`.uf2`) from https://micropython.org/download/RPI_PICO/ (your board is an RP2040 Pico clone, so the standard Pico build is the right one).
2. Hold the **BOOTSEL** button and plug the Pico into your computer with the USB-C cable. Let go once it's plugged in.
3. A drive called **RPI-RP2** appears. Drag the `.uf2` file onto it. The Pico reboots and the drive disappears. That's normal.

### 2. Install Thonny
1. Get it from https://thonny.org and install.
2. Bottom right corner of Thonny: click the interpreter name and choose **MicroPython (Raspberry Pi Pico)**. The Shell should show `>>>`.

### 3. Find out which servo you have
1. Wire up one servo (signal to GP0, power from the 5V supply, grounds joined).
2. Open `servo_test.py` in Thonny and press **Run** (green arrow).
3. Watch it: keeps turning = 360° (continuous); goes to a spot and holds = 180° (positional).
4. For a 360° servo, the last part of the test sweeps 1440–1560 µs. Note the value where it is fully still and put it in `NEUTRAL_US` in `main.py` (one number per reel). Repeat with `SERVO_PIN = 1` and `2` for the other servos.

### 4. Load the controller
1. Open `main.py` in Thonny and set `SERVO_MODE`.
2. **File > Save as… > Raspberry Pi Pico**, name it exactly `main.py`.
3. Press Run, or unplug and replug: it now starts automatically on every power-up, even without a computer (power the Pico from USB or feed 5V into its VSYS pin).
4. Press START, then each STOP. The Shell prints `START` / `STOP reel 1` etc., which helps check the buttons.

## Tuning

| Setting | What it changes |
|---|---|
| `SPIN_OFFSET_US` | Spin speed (default 450; bigger = faster, most 360 servos top out around 400-500). Negative reverses direction. |
| `SPEED_VARIATION_US` | Makes each reel spin at a slightly different speed. |
| `SLOWDOWN_MS` | How long a reel takes to stop after its STOP (default 60 ms, a quick snap like a real reel; 0 = instant). |
| `WINDUP_MS`, `SPINUP_MS`, `BOUNCE_MS` | Real-reel feel: short backwards kick before spinning, ramp to full speed, little brake kick when it lands. 0 turns each off. |
| `speed 450` (typed over USB) | Changes spin speed live without re-saving, to find the value you like. Then put it in `SPIN_OFFSET_US`. |
| `NEUTRAL_US` | Per-reel "stopped" pulse for 360° servos. Adjust if a stopped reel creeps. |
| `SYMBOL_ANGLES`, `STEP_MS` | Positional mode: where the symbols are and how fast it flicks through them. |

## Troubleshooting
- **Stopped reel slowly creeps (360°):** adjust that reel's `NEUTRAL_US` by ±5–10. Some cheap 360° servos also have a small trim screw.
- **Servos twitch or the Pico resets:** the power supply is too weak or the grounds aren't joined.
- **A button does nothing:** check that it goes from the right GP pin to G, and watch the Shell for the `STOP reel N` message.
- **Servo hums at the end of its travel (180°):** reduce the largest value in `SYMBOL_ANGLES` (e.g. 150 to 140), or narrow `MIN_US`/`MAX_US`.

## Quick option: one-file firmware (no Thonny)

Two ready-made `.uf2` files have MicroPython and the controller built in (MicroPython v1.28.0, standard Pico build):
- `slot-reels-360-servos.uf2`: for 360° (continuous) servos
- `slot-reels-180-servos.uf2`: for normal 180° servos

Flash: hold BOOTSEL, plug in the USB-C, let go, then drag the right file onto the **RPI-RP2** drive. It reboots and the reels work straight away on every power-up. To switch to the other servo type, flash the other file the same way.

These use the default settings (pins 0/1/2 for servos, 6/7/8/9 for buttons). Changing a setting means a rebuild. Or flash the normal MicroPython `.uf2` and use the Thonny method above. Note: while one of these files is installed, the built-in controller always runs at power-up, even if you save a `main.py` with Thonny. Go back to the plain MicroPython `.uf2` if you want to use your own `main.py`.
