# HANDOFF: 3-reel servo slot machine (Pico + 3x MG90S)

This file is a self-contained summary of everything made so far in the "slot machine servo motor" project, so another project (or another Claude) can pick it up without the earlier chat. The source code is included in full below. The other files it mentions (`wiring.png` and the two `.uf2` firmware files) sit next to this file in the `slot-reels/` folder and in `slot-reels-handoff.zip`.

## 1. Status at a glance

- **Code:** written and complete (`main.py`, `servo_test.py`), plus two prebuilt one-file firmwares.
- **Tested on real hardware:** **no, nothing has run on the real board yet.** Everything below is untested.
- **Servo type:** **still unknown.** The MG90S comes as 180° (positional) or 360° (continuous) and they look identical. This decides which firmware/mode to use (see section 5).
- **Reels:** not built yet. Plan is cardboard drums, no 3D printer (section 8).

## 2. Goal

A 3-reel slot machine:
- One **START** button sets all three reels spinning.
- Each reel has its **own STOP button**. Pressing it stops only that reel; the other reels keep spinning until their own STOP is pressed.
- Runs on its own at power-up, no computer needed.

## 3. Hardware

| Part | Details |
|---|---|
| Microcontroller | Black **RP2040 "Pico" clone**, USB-C, has a BOOTSEL button, pins labelled 0-29, `G` = ground. Uses the standard Raspberry Pi Pico MicroPython build. |
| Servos | 3x **MG90S** (metal gear micro servo). Wires: brown = ground, red = +5V, orange = signal. 180° vs 360° version not yet confirmed. |
| Buttons | 4 momentary push buttons (1 START, 3 STOP). Two legs each. No resistors needed (internal pull-ups). |
| Servo power | A **separate 5V supply, 2A or more** (5V adapter, phone charger with a cut USB cable, or 4x AA batteries ≈ 6V). **Never** power servos from the Pico's 3V3 pin. |
| Optional | 470-1000 µF capacitor across the servo +5V / GND rails to absorb start-up spikes. |
| Pico power | USB-C to a computer or phone charger (or 5V into VSYS). |

## 4. Wiring

All used pins are on the **left side** of the board (USB-C at the top, labels facing you). See `wiring.png`.

| From | To (on the Pico) |
|---|---|
| Servo 1 orange (signal) | **GP0** (pin labelled 0) |
| Servo 2 orange (signal) | **GP1** |
| Servo 3 orange (signal) | **GP2** |
| START button, one leg | **GP6** |
| STOP reel 1 button, one leg | **GP7** |
| STOP reel 2 button, one leg | **GP8** |
| STOP reel 3 button, one leg | **GP9** |
| Other leg of all 4 buttons | the **G** pin between pins 4 and 5 |
| All 3 servo brown wires | ground: the **G** pin between pins 4 and 5, joined with the external supply's minus (−) |
| All 3 servo red wires | **+5V of the separate supply** (NOT the Pico) |
| External supply minus (−) | same ground: the **G** between pins 4 and 5 (**shared ground is mandatory**) |

Ground summary: the 3 brown servo wires, the supply's minus, the second leg of all 4 buttons and the Pico G pin (between 4 and 5) are all joined together. On a breadboard, use the blue (−) rail as ground and the red (+) rail as the servo 5V.

Notes:
- Leave every other hole empty. The unlabelled top-right pins are power pins; don't use them.
- The Pico's 3.3V signal drives MG90S servos fine.
- Without the shared ground, servos jitter or ignore the signal. A weak supply makes the Pico reset or servos twitch.
- Pins can be changed via `SERVO_PINS`, `START_PIN`, `STOP_PINS` at the top of `main.py` (but the prebuilt `.uf2` files use the defaults above).

## 5. The 180° vs 360° servo caveat (important)

| Version | Behaviour | For reels |
|---|---|---|
| **180° (positional)**, most common | Goes to an angle 0-180° and holds. Has a physical end stop, **cannot turn continuously.** | Only a "flicking" reel: steps back and forth across 6 symbols in half a turn. Always stops lined up on a symbol. |
| **360° (continuous rotation)** | Pulse sets speed/direction; ~1500 µs = stopped. No position feedback. | Real spinning reels. Stops wherever it happens to be (not lined up on a symbol). |

How to tell: check the box/listing for "360°" or "continuous", or run `servo_test.py`: a 360° servo keeps turning, a 180° one moves to a spot and holds.

The code handles both with one setting at the top of `main.py`:
```python
SERVO_MODE = "continuous"   # 360° servos
SERVO_MODE = "positional"   # 180° servos
```

Options if the servos turn out to be 180° but real spinning is wanted: buy MG90S 360° versions (cheap, same size, easiest), or convert them (open the case, cut the end-stop tab off the output gear, replace the pot with two equal resistors or glue it centred; fiddly and permanent).

For 360° reels that should land exactly on a symbol, a position sensor per reel would be needed later (e.g. magnet + hall sensor, or a microswitch with a bump per symbol). Not implemented.

## 6. The two UF2 builds

Two ready-made one-file firmwares, each with **MicroPython v1.28.0 (standard Pico build)** plus `main.py` frozen in, default settings and default pins:

| File | Use when |
|---|---|
| `slot-reels-360-servos.uf2` | servos are 360° / continuous (`SERVO_MODE = "continuous"`) |
| `slot-reels-180-servos.uf2` | servos are normal 180° / positional (`SERVO_MODE = "positional"`) |

- After flashing, the controller runs at every power-up, no computer needed.
- To switch servo type, flash the other file.
- Changing any setting (pins, speeds, `NEUTRAL_US`) needs a rebuild, or use the Thonny route instead.
- While one of these is installed, the built-in controller always runs, **even if you save a `main.py` with Thonny**. Flash the plain MicroPython `.uf2` to go back to your own `main.py`.

## 7. How to flash / load

### Option A: one-file UF2 (no Thonny)
1. Hold **BOOTSEL**, plug the USB-C into the computer, release.
2. A drive **RPI-RP2** appears.
3. Drag the right `slot-reels-*.uf2` onto it. The Pico reboots and the drive disappears (normal). Done.

### Option B: plain MicroPython + Thonny (editable settings)
1. Download the Raspberry Pi Pico MicroPython `.uf2` from https://micropython.org/download/RPI_PICO/ and flash it with BOOTSEL as above.
2. Install Thonny (https://thonny.org). Bottom-right interpreter: **MicroPython (Raspberry Pi Pico)**. The Shell shows `>>>`.
3. **Identify the servo:** wire one servo (signal GP0, external 5V, shared ground), open `servo_test.py`, press Run. Keeps turning = 360°; moves and holds = 180°. For 360°, note the pulse in the 1440-1560 µs sweep where it is fully still and put it in `NEUTRAL_US` (one value per reel; repeat with `SERVO_PIN = 1` and `2`). Do not save `servo_test.py` as `main.py`.
4. Open `main.py`, set `SERVO_MODE`, then **File > Save as… > Raspberry Pi Pico**, name it exactly `main.py`.
5. Press Run or replug. Press START then each STOP; the Shell prints `START` / `STOP reel N`.

### Tuning (in `main.py`)
| Setting | Effect |
|---|---|
| `SPIN_OFFSET_US` | Spin speed (bigger = faster, max ~500; negative reverses). |
| `SPEED_VARIATION_US` | Per-reel speed difference so they don't look identical. |
| `SLOWDOWN_MS` | Coast-down time after STOP (0 = instant). |
| `NEUTRAL_US` | Per-reel "stopped" pulse for 360° servos; adjust ±5-10 if a stopped reel creeps. |
| `SYMBOL_ANGLES`, `STEP_MS` | Positional mode symbol angles and flick speed. |
| `MIN_US`, `MAX_US` | Pulse for 0° and 180° (positional). Narrow if the servo hums at end of travel. |

### Troubleshooting
- Stopped reel creeps (360°): tweak that reel's `NEUTRAL_US` by ±5-10 (some servos also have a trim screw).
- Servos twitch / Pico resets: supply too weak or grounds not joined.
- Button does nothing: check it goes GP pin to G; watch the Shell for `STOP reel N`.
- Servo hums at end of travel (180°): lower the top value in `SYMBOL_ANGLES` (150 to 140) or narrow `MIN_US`/`MAX_US`.

## 8. Building the reels (no 3D printer)

Direct drive: each reel is a drum fixed straight onto its servo horn, no gears or axles.

1. **Drums:** for each reel, cut two identical cardboard discs (about 6-8 cm across) and wrap a strip of card around their edges to make a drum, or use a ready-made cylinder (cardboard tube, small round tin lid, plastic cup). Keep all three the same size.
2. **Symbols:** draw or print symbols on a paper strip and glue it round the drum. For **360°** servos, spread the symbols evenly round the whole drum. For **180°** servos, only half the drum (0-150°, six symbols 30° apart) is ever shown, so put the symbols on that half.
3. **Attach to the servo:** push the round or cross servo horn onto the servo shaft first, then **hot-glue the centre of one drum face onto the horn**, centred so it doesn't wobble. Keep the horn screw if possible so the drum can be removed.
4. **Mount the servos:** hot-glue the three servos **side by side** on a board or inside a shoebox/cardboard box, shafts all pointing the same way, with enough gap that the drums don't touch.
5. **Front panel:** a piece of card in front with **one window per reel** cut out so only one symbol (or one row) shows per reel. Mount the 4 buttons on this panel or the box below it (START plus a STOP under each reel).
6. Keep wiring tidy behind the panel; put the Pico and power supply inside the box.

Tip: light drums matter. MG90S servos are small; heavy drums will spin slowly and stress the gears.

## 9. Untested / unknowns

- **Nothing has run on real hardware.** The code, wiring and UF2 files are untested on the actual board and servos.
- **Servo type (180° vs 360°) is unknown.** Run `servo_test.py` or check the packaging first.
- `NEUTRAL_US` values for 360° servos are the 1500 default and will likely need per-servo trimming.
- Positional mode angle range (0-150°) and `MIN_US`/`MAX_US` (500/2500) are MG90S typical values, not measured.
- The cardboard reel build has not been tried; drum size/weight vs servo torque is a guess.

## 10. Open next steps

1. Identify the servo type (`servo_test.py`), then flash the matching UF2 or set `SERVO_MODE`.
2. Wire everything per section 4 and do a first power-up test; confirm `START` / `STOP reel N` in Thonny's Shell.
3. For 360°: trim `NEUTRAL_US` per reel so stopped reels don't creep.
4. Build the cardboard reels, box and front panel (section 8).
5. Tune speed, slowdown and symbol angles to taste.
6. Possible extras: symbol-accurate stopping for 360° reels (hall sensor / microswitch per reel), win detection, a buzzer or LEDs for wins, a coin/lever START.

## 11. Files in this project

| File | What it is |
|---|---|
| `HANDOFF.md` | this document |
| `README.md` | the user-facing setup guide (content folded into this document) |
| `main.py` | the controller (full source below) |
| `servo_test.py` | servo type test and neutral finder (full source below) |
| `wiring.png` | wiring diagram drawn to match the user's board |
| `slot-reels-360-servos.uf2` | MicroPython v1.28.0 + controller, continuous mode |
| `slot-reels-180-servos.uf2` | MicroPython v1.28.0 + controller, positional mode |

## 12. Full source: `main.py`

```python
# main.py  -  3-reel slot machine controller for Raspberry Pi Pico / RP2040 (MicroPython)
#
#   START button  -> all three reels start spinning
#   STOP 1/2/3    -> stops only that reel; the others keep spinning until stopped
#
# Save this file to the Pico as "main.py" so it runs automatically on power-up.
# Run servo_test.py first to find out which kind of MG90S you have.

from machine import Pin, PWM
import time
import random

# ---------------------------------------------------------------------------
# SETTINGS  (this is the only part you should need to change)
# ---------------------------------------------------------------------------

# "continuous" = 360 degree MG90S (spins forever, no position control)
# "positional" = normal 180 degree MG90S (moves to an angle and holds it)
SERVO_MODE = "continuous"

SERVO_PINS = (0, 1, 2)          # GP0, GP1, GP2  -> reel 1, 2, 3 signal wires (orange)
START_PIN = 6                   # GP6  -> START button
STOP_PINS = (7, 8, 9)           # GP7, GP8, GP9 -> STOP buttons for reel 1, 2, 3

# --- continuous (360) servos ---
# Pulse width in microseconds where the servo stands still. Nominally 1500,
# but every cheap 360 servo is a little different. If a reel creeps when it
# should be stopped, nudge its value up or down by 5-10 until it stays still.
NEUTRAL_US = [1500, 1500, 1500]
# How far from neutral to drive when spinning (bigger = faster, max ~500).
# Use a negative number to spin the other way.
SPIN_OFFSET_US = 250
# Give each reel a slightly different speed so they don't look identical.
SPEED_VARIATION_US = (0, 20, -20)
# Time to slow down to a stop after its button is pressed (0 = instant).
SLOWDOWN_MS = 400

# --- positional (180) servos ---
# The reel jumps through these angles while "spinning" and stops on one.
# Six symbols spread over 0-150 degrees = one symbol every 30 degrees.
SYMBOL_ANGLES = (0, 30, 60, 90, 120, 150)
STEP_MS = 90                    # time on each symbol while spinning (smaller = faster)
MIN_US, MAX_US = 500, 2500      # pulse for 0 and 180 degrees (MG90S typical)

DEBOUNCE_MS = 30
LOOP_MS = 5

# ---------------------------------------------------------------------------


class Button:
    """Button wired from a GPIO to GND, using the Pico's internal pull-up.
    pressed() returns True once per press (debounced)."""

    def __init__(self, pin_no):
        self.pin = Pin(pin_no, Pin.IN, Pin.PULL_UP)
        self.stable = self.pin.value()
        self.last_raw = self.stable
        self.changed_at = time.ticks_ms()

    def pressed(self):
        raw = self.pin.value()
        now = time.ticks_ms()
        if raw != self.last_raw:
            self.last_raw = raw
            self.changed_at = now
            return False
        if raw != self.stable and time.ticks_diff(now, self.changed_at) >= DEBOUNCE_MS:
            self.stable = raw
            return raw == 0          # 0 = pressed (pulled to GND)
        return False


class Servo:
    def __init__(self, pin_no):
        self.pwm = PWM(Pin(pin_no))
        self.pwm.freq(50)            # standard servo frame: 20 ms

    def pulse_us(self, us):
        self.pwm.duty_ns(int(us * 1000))

    def angle(self, deg):
        deg = max(0, min(180, deg))
        self.pulse_us(MIN_US + (MAX_US - MIN_US) * deg / 180)

    def off(self):
        self.pwm.duty_ns(0)          # no pulse = servo goes limp


class ContinuousReel:
    """360 degree servo: spin at a speed, stop at the neutral pulse."""

    def __init__(self, index):
        self.servo = Servo(SERVO_PINS[index])
        self.neutral = NEUTRAL_US[index]
        self.spin_us = self.neutral + SPIN_OFFSET_US + SPEED_VARIATION_US[index]
        self.spinning = False
        self.stopping_since = None
        self.servo.pulse_us(self.neutral)

    def start(self):
        self.spinning = True
        self.stopping_since = None
        self.servo.pulse_us(self.spin_us)

    def stop(self):
        if self.spinning:
            self.spinning = False
            self.stopping_since = time.ticks_ms()

    def update(self):
        if self.stopping_since is None:
            return
        elapsed = time.ticks_diff(time.ticks_ms(), self.stopping_since)
        if SLOWDOWN_MS <= 0 or elapsed >= SLOWDOWN_MS:
            self.servo.pulse_us(self.neutral)
            self.stopping_since = None
        else:
            frac = 1 - elapsed / SLOWDOWN_MS          # 1 -> 0
            self.servo.pulse_us(self.neutral + (self.spin_us - self.neutral) * frac)


class PositionalReel:
    """180 degree servo: steps through symbol angles, stops on one of them."""

    def __init__(self, index):
        self.servo = Servo(SERVO_PINS[index])
        self.symbol = 0
        self.spinning = False
        self.last_step = time.ticks_ms()
        self.direction = 1
        self.servo.angle(SYMBOL_ANGLES[self.symbol])

    def start(self):
        self.spinning = True
        # random start offset so the reels don't step in lockstep
        self.last_step = time.ticks_add(time.ticks_ms(), -random.randint(0, STEP_MS))

    def stop(self):
        self.spinning = False         # stays on the symbol it is showing

    def update(self):
        if not self.spinning:
            return
        now = time.ticks_ms()
        if time.ticks_diff(now, self.last_step) < STEP_MS:
            return
        self.last_step = now
        # bounce back and forth: a 180 degree servo can't go round
        nxt = self.symbol + self.direction
        if nxt < 0 or nxt >= len(SYMBOL_ANGLES):
            self.direction = -self.direction
            nxt = self.symbol + self.direction
        self.symbol = nxt
        self.servo.angle(SYMBOL_ANGLES[self.symbol])


def main():
    Reel = ContinuousReel if SERVO_MODE == "continuous" else PositionalReel
    reels = [Reel(i) for i in range(3)]
    start_btn = Button(START_PIN)
    stop_btns = [Button(p) for p in STOP_PINS]
    print("Slot reels ready (%s mode). Press START." % SERVO_MODE)

    try:
        while True:
            if start_btn.pressed():
                print("START")
                for r in reels:
                    r.start()
            for i, b in enumerate(stop_btns):
                if b.pressed():
                    print("STOP reel", i + 1)
                    reels[i].stop()
            for r in reels:
                r.update()
            time.sleep_ms(LOOP_MS)
    except KeyboardInterrupt:
        # Ctrl+C / Stop in Thonny: park everything safely
        for r in reels:
            r.spinning = False
            if isinstance(r, ContinuousReel):
                r.servo.pulse_us(r.neutral)
        time.sleep_ms(100)
        for r in reels:
            r.servo.off()
        print("Stopped.")


main()
```

## 13. Full source: `servo_test.py`

```python
# servo_test.py  -  find out which kind of MG90S you have, and trim its "stop" point.
# Open in Thonny and press Run (F5). Do NOT save this as main.py.
#
# Watch the servo on SERVO_PIN:
#   * It keeps turning round and round in step 2, then reverses in step 3
#       -> 360 degree (continuous) servo. Use SERVO_MODE = "continuous" in main.py.
#   * It moves to one position, holds, then moves to another and holds
#       -> 180 degree (positional) servo. Use SERVO_MODE = "positional".

from machine import Pin, PWM
import time

SERVO_PIN = 0          # test one servo at a time: 0, 1 or 2

pwm = PWM(Pin(SERVO_PIN))
pwm.freq(50)

def pulse(us, label, secs):
    print(label, "(%d us)" % us)
    pwm.duty_ns(us * 1000)
    time.sleep(secs)

pulse(1500, "1. Centre / should be still", 2)
pulse(1800, "2. Forward", 3)
pulse(1200, "3. Backward", 3)
pulse(1500, "4. Centre again", 2)

# Neutral finder for 360 servos: watch for the value where it stops creeping.
print("Sweeping 1440..1560 us; note the value(s) where it is completely still")
for us in range(1440, 1561, 10):
    pulse(us, "   neutral?", 1.5)

pwm.duty_ns(0)
print("Done. Put the still value into NEUTRAL_US in main.py.")
```
