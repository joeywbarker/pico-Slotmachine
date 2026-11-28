# Handoff: slot machine light show and attract mode

This file is self-contained. It holds everything made so far in the "slot machine lights show" project (2026-11-28): the goal, hardware, wiring, design, status and the full source code. A Claude receiving it can rebuild the project files from the code blocks at the end.

## Summary for the receiving Claude

**Goal:** an LED light show for a slot machine. It runs an attract mode while the machine is idle and changes pattern on game events: coin in, spin, win, big win, jackpot, door open, tilt.

**The person's hardware:**
- Raspberry Pi Pico (runs the show, MicroPython)
- Arduino Uno (optional input helper)
- A 5 V addressable LED strip. From a photo: black PCB, 5050 LEDs, +5V / Din / DO / GND pads, cuttable at every LED, so WS2812B-type. The person estimates about 100 LEDs and won't count them by hand.

**Key decisions:**
- The Pico drives the strip on GP0 through a 74AHCT125 level shifter and a 330 ohm resistor, with a 1000 uF cap at the strip input.
- Machine signals reach the Pico through PC817 optocouplers on GP2 to GP8, active LOW with internal pull-ups. This isolates the machine's 12 V or 24 V circuits.
- The Uno is optional. It reads the same optocoupler outputs on D2 to D8 and sends one word per line ("coin", "door_end"...) at 9600 baud to Pico GP1 through a 1 k / 2 k divider.
- Events can also be typed over USB serial (Thonny shell), so everything is testable without the machine.
- Power for 100 LEDs: 5 V supply of 6 A or more, brightness capped at 35% (about 2 A typical), 5 A fuse, power injected at both ends of the strip.

**Event priorities (state machine in main.py):**
DOOR > TILT (both held until cleared) > JACKPOT (20 s) > BIGWIN (10 s) > WIN (4 s) > SPIN (up to 6 s) > COIN (0.7 s) > IDLE > ATTRACT (after 45 s idle, 5 patterns cycling every 15 s). A smaller win can't cut off a bigger one, a coin doesn't interrupt a celebration, and a new spin does.

**LED count:** `NUM_LEDS = 100` is an estimate. With `COUNT_TEST = True` the Pico shows a 20 s ruler at power-up (every 10th LED red, every 50th blue, every 100th green, the rest dim white, driving up to 300 LEDs). The last lit LED is the real count.

**Testing status:** simulated only. The state machine and all patterns were run in CPython with mocked `machine`, `neopixel` and clock modules: a scripted sequence of coin, spin, win, jackpot, door and tilt (including a GPIO input) produced the correct transitions, and every pixel value stayed a valid 0 to 255 integer. Nothing has run on real hardware yet. The Uno sketch has not been compiled.

**Open items:**
1. Real LED count (run the count test, set `NUM_LEDS`, then `COUNT_TEST = False`).
2. Which signals the person's machine actually has, and their voltages (AC or DC, 5 / 12 / 24 V), which set the optocoupler resistors.
3. Machine make and model (unknown).
4. First run on real hardware.
5. Offered but not built: a browser preview of the patterns.

## Files in the project folder

```
slot-lights/
  README.md                                   build guide (reproduced below)
  HANDOFF.md                                  this file
  pico/main.py                                Pico firmware (MicroPython)
  uno/uno_input_bridge/uno_input_bridge.ino   optional Uno helper
```

---

# Build guide (README.md)

An LED light show that runs an attract mode while the machine sits unplayed, then switches pattern on game events: coin in, spin, win, big win, jackpot, door open and tilt.

## Architecture

```
 Slot machine signals            Optocouplers            Pico (MicroPython)        LEDs
 (coin, spin, win lamps,  --->  PC817 x7, isolate  --->  GP2-GP8 inputs     --->  WS2812B strip
  door switch, tilt...)          machine from Pico        state machine            via 74AHCT125
                                                          + patterns, GP0 out      level shifter
                                       (optional)
                                 Arduino Uno helper --UART--> Pico GP1
```

* **Pico does the lights.** It has 3.3 V logic, fast enough for smooth 50 fps animation, and plenty of RAM for hundreds of LEDs.
* **Optocouplers on every machine signal.** They keep the machine's 12 V or 24 V lamp and switch circuits fully separate from the Pico, so a wiring mistake can't damage either side.
* **The Uno is optional.** Use it if you need more inputs or want a second board near the machine wiring. It sends plain words ("coin", "win" and so on) to the Pico over serial. The Pico alone handles 7 inputs, which covers the usual signals.
* **Everything can be tested without the machine.** Type the event words into Thonny's shell over USB and the lights react.

## Assumptions (change them in the CONFIG block at the top of `pico/main.py`)

| Setting | Assumed | Where |
|---|---|---|
| LED type | WS2812B (NeoPixel), 5 V, GRB | `neopixel` module |
| LED count | 100 (estimate; the power-up count test shows the real number) | `NUM_LEDS`, `COUNT_TEST` |
| Brightness cap | 35% | `BRIGHTNESS` |
| Data pin | GP0 | `LED_PIN` |
| Inputs | GP2 coin, GP3 spin, GP4 win, GP5 big win, GP6 jackpot, GP7 door, GP8 tilt | `INPUTS` |
| Signal polarity | Active LOW at the Pico (optocoupler on = pin pulled to GND) | `Input` class |

If your machine doesn't provide one of these signals, leave its pin unconnected. The pull-up keeps it inactive.

## Parts list

| Qty | Part | Notes |
|---|---|---|
| 1 | Raspberry Pi Pico or Pico W | with MicroPython installed |
| 1 | WS2812B-style 5 V strip (5050 LEDs, +5V / Din / GND pads) | yours, about 100 LEDs |
| 1 | 5 V power supply, 6 A or more | 100 LEDs can draw 6 A at full white. At the 35% cap expect about 2 A, so 6 A leaves headroom. Allow about 1 A per 20 LEDs if you raise brightness. |
| 1 | 74AHCT125 (or 74HCT245) level shifter | lifts the 3.3 V data to 5 V so the strip reads it reliably |
| 1 | 330 to 470 ohm resistor | in series with the data line, close to the strip |
| 1 | 1000 uF, 10 V electrolytic capacitor | across 5 V and GND at the strip input |
| 7 | PC817 optocouplers | one per machine signal |
| 7 | Input resistors for the optocoupler LEDs | 330 ohm for a 5 V signal, 1 k for 12 V, 2.2 k for 24 V |
| 7 | 1N4148 diodes | reverse protection across each optocoupler LED, and lets AC lamp signals work (half wave) |
| 1 | Arduino Uno (optional) | input helper |
| 1 | 1 k + 2 k resistor pair (optional) | Uno TX 5 V to Pico 3.3 V divider |
| - | Perfboard, screw terminals, 18 AWG wire for LED power, fuse holder with a 5 A fuse | |

## Wiring

### LED strip
```
5 V PSU +  ---- fuse ----+---- strip 5V ----+
                         |                  |
                     1000 uF cap            +---- 74AHCT125 VCC (pin 14)
                         |
5 V PSU -  --------------+---- strip GND ---+---- 74AHCT125 GND (pin 7) + pin 1 (/OE) ---- Pico GND
Pico GP0  ---- 74AHCT125 pin 2 (1A)
74AHCT125 pin 3 (1Y) ---- 330 ohm ---- strip DIN
```
* Always join Pico GND and the LED supply GND.
* Power the Pico from USB while developing. For a permanent install, feed 5 V into VSYS (pin 39) through a Schottky diode (1N5817), which stops it back-feeding into USB.
* At 100 LEDs, also run 5 V and GND from the supply to the far end of the strip. Without it the far end turns orange or dim on white.

### One machine signal (repeat for each)
```
Machine signal + ---- R (330 / 1k / 2.2k) ---- PC817 pin 1 (anode)
Machine signal - (machine GND) --------------- PC817 pin 2 (cathode)
                 1N4148 across pins 1-2, band toward pin 1

PC817 pin 4 (collector) ---- Pico GPx   (internal pull-up does the rest)
PC817 pin 3 (emitter)   ---- Pico GND
```
Good places to tap a signal:
* **Coin:** coin acceptor's coin or credit pulse line, or the coin meter.
* **Spin:** the spin button or handle switch (tap across it with a separate optocoupler, don't load the switch directly).
* **Win, big win, jackpot:** the win, payout or hand-pay lamp, or the hopper motor supply.
* **Door:** the door switch (use a spare contact if it has one).
* **Tilt:** the tilt or service lamp.

Measure each signal with a multimeter first (voltage, and AC or DC) so you pick the right resistor. Work on the machine with it unplugged.

### Optional Arduino Uno helper
* Wire the optocoupler outputs to Uno D2 to D8 instead of (or as well as) the Pico.
* Uno TX (D1) ---- 1 k ---- Pico GP1, and 2 k from GP1 to GND.
* Uno GND to Pico GND.
* Upload `uno/uno_input_bridge/uno_input_bridge.ino`. Disconnect the D1 wire while uploading.

## Installing the firmware

1. Install MicroPython on the Pico: hold BOOTSEL, plug in USB, and drag the RP2040 (or RP2350 for a Pico 2) `.uf2` from micropython.org onto the drive that appears.
2. Open Thonny, choose the MicroPython (Raspberry Pi Pico) interpreter.
3. Open `pico/main.py`, then File > Save as > Raspberry Pi Pico, named `main.py`. It runs on every power-up.

### Finding your LED count
With `COUNT_TEST = True`, the strip shows a ruler for 20 s at power-up: LED 10, 20, 30... red, 50 and 150 blue, 100 and 200 green, the rest dim white. The last lit LED is your count, so count the red ones (tens) and add the white ones after the last red. Set `NUM_LEDS` to that, set `COUNT_TEST = False`, and save again.

Or measure: the strip length in metres times the LEDs per metre (usually 30, 60 or 144, often printed on the reel or listing).

## Testing without the machine

With the Pico connected in Thonny, type into the shell and press Enter:

| Command | What you see |
|---|---|
| `coin` | gold sparkle bursting from the centre, then calm idle breathe |
| `spin` | fast spinning rainbow segments, like reels |
| `win` | gold flashing with white sparkles, 4 s |
| `bigwin` | rainbow strobe chase, 10 s |
| `jackpot` | red and gold wig-wag with white bursts, 20 s |
| `door` / `door_end` | dim white work light while the door is open |
| `tilt` / `reset` | slow red pulse until reset |
| `attract` | jump straight to attract mode |
| `next` | skip to the next attract pattern |

You can also touch a jumper wire from an input pin (GP2 to GP8) to GND to fake a signal.

## How the state machine behaves

* **Attract mode** cycles rainbow, marquee chase, bouncing comet, twinkle and purple breathe, 15 s each. It starts at power-up and after 45 s with no activity.
* **Coin** plays a short burst, then **idle** (credits waiting).
* **Spin** plays the reel pattern until a win arrives, or for 6 s, then back to idle.
* **Win, big win, jackpot** play for their set time, then idle. A smaller win can't cut short a bigger celebration, and a coin during a celebration doesn't interrupt it. A new spin does.
* **Door open** and **tilt** override everything until cleared, then return to idle.

## Adding your own pattern

Write a function that takes `t` (ms since the pattern started) and fills `buf`, then add it to `ATTRACT_PLAYLIST` or to `PATTERN_FOR` for an event:

```python
def p_police(t):
    on = (t // 200) % 2
    for i in range(NUM_LEDS):
        buf[i] = (255, 0, 0) if (i < NUM_LEDS // 2) == on else (0, 0, 255)

ATTRACT_PLAYLIST.append(p_police)
```

A note on regulations: if the machine is in a licensed venue or still in commercial service, wiring into its signals may need approval from whoever regulates it where you are. For a home or collector machine this doesn't apply.

---

# Source: pico/main.py

```python
# Slot machine light show / attract mode
# Raspberry Pi Pico (or Pico W) running MicroPython, driving WS2812B LEDs.
#
# Copy this file to the Pico as main.py (Thonny: File > Save as > Raspberry Pi Pico).
# It starts on power-up. Edit the CONFIG block below to match your build.
#
# Events come from three places, all handled the same way:
#   1. GPIO inputs (machine signals through optocouplers, active LOW)
#   2. Text commands over USB serial (type "coin", "spin", "win" ... in Thonny's shell)
#   3. Text commands from the Arduino Uno helper on UART0 RX (GP1), same words

import time
import math
import sys
import machine
import neopixel

try:
    import select
    _poll = select.poll()
    _poll.register(sys.stdin, select.POLLIN)
except Exception:
    _poll = None

# ---------------------------------------------------------------- CONFIG
LED_PIN = 0              # GP0 -> 330 ohm resistor -> LED strip DIN (via level shifter)
NUM_LEDS = 100           # total LEDs on the strip (run the count test to find the real number)
COUNT_TEST = True        # at power-up, show an LED ruler for 20 s. Set False once NUM_LEDS is right.
COUNT_MAX = 300          # the ruler drives this many LEDs so it can't come up short
BRIGHTNESS = 0.35        # 0.0-1.0 global cap. Keeps current (and heat) down.
FPS = 50

# Optional zones: name -> (first LED, count). Patterns use the whole strip,
# but WIN/JACKPOT use "topper" for extra flash if you define it.
ZONES = {
    "all": (0, NUM_LEDS),
    # "topper": (0, 20),
    # "cabinet": (20, 40),
}

# GPIO inputs: pin -> (event name, mode)
#   mode "edge":  fires once when the signal goes active (coin pulse, win pulse)
#   mode "level": event while active, "<name>_end" when released (door switch)
INPUTS = {
    2: ("coin", "edge"),      # coin acceptor / credit pulse
    3: ("spin", "edge"),      # spin button or handle
    4: ("win", "edge"),       # win / payout signal (hopper motor, win lamp)
    5: ("bigwin", "edge"),    # big win lamp, or second payout line
    6: ("jackpot", "edge"),   # jackpot / hand-pay lamp
    7: ("door", "level"),     # main door switch
    8: ("tilt", "level"),     # tilt / fault / service lamp
}
DEBOUNCE_MS = 30

# Optional UART from the Arduino Uno helper (Uno TX -> divider -> GP1).
USE_UART = True
UART_ID, UART_TX, UART_RX, UART_BAUD = 0, 12, 1, 9600  # TX pin unused, kept off GP0

# Timings (ms)
ATTRACT_AFTER_MS = 45_000      # no activity this long -> attract mode
ATTRACT_PATTERN_MS = 15_000    # how long each attract pattern runs
SPIN_MAX_MS = 6_000            # spin pattern stops after this if no result arrives
WIN_MS = 4_000
BIGWIN_MS = 10_000
JACKPOT_MS = 20_000            # jackpot keeps going until next coin/spin or this
COIN_FLASH_MS = 700

# ---------------------------------------------------------------- LED helpers
np = neopixel.NeoPixel(machine.Pin(LED_PIN), NUM_LEDS)
buf = [(0, 0, 0)] * NUM_LEDS


def clamp(v):
    return 0 if v < 0 else (255 if v > 255 else int(v))


def wheel(pos):
    """0-255 -> rainbow colour."""
    pos = int(pos) & 255
    if pos < 85:
        return (255 - pos * 3, pos * 3, 0)
    if pos < 170:
        pos -= 85
        return (0, 255 - pos * 3, pos * 3)
    pos -= 170
    return (pos * 3, 0, 255 - pos * 3)


def scale(c, k):
    return (clamp(c[0] * k), clamp(c[1] * k), clamp(c[2] * k))


def fill(c):
    for i in range(NUM_LEDS):
        buf[i] = c


def fade_all(k):
    for i in range(NUM_LEDS):
        buf[i] = scale(buf[i], k)


def show():
    b = BRIGHTNESS
    for i in range(NUM_LEDS):
        c = buf[i]
        np[i] = (int(c[0] * b), int(c[1] * b), int(c[2] * b))
    np.write()


GOLD = (255, 170, 0)
RED = (255, 0, 0)
WHITE = (255, 255, 255)
GREEN = (0, 255, 40)
BLUE = (0, 60, 255)
PURPLE = (160, 0, 255)

# Simple pseudo-random (no dependency on urandom differences between ports)
_seed = 12345


def rnd(n):
    global _seed
    _seed = (_seed * 1103515245 + 12345) & 0x7FFFFFFF
    return _seed % n


# ---------------------------------------------------------------- patterns
# Each pattern draws one frame into buf. t = ms since the pattern started.

def p_rainbow(t):
    off = t // 8
    for i in range(NUM_LEDS):
        buf[i] = wheel(i * 256 // NUM_LEDS + off)


def p_marquee(t):
    """Classic theatre-marquee chase in gold, every 3rd bulb lit."""
    step = (t // 120) % 3
    for i in range(NUM_LEDS):
        buf[i] = GOLD if (i % 3) == step else (25, 12, 0)


def p_comet(t, color=(0, 180, 255), speed=60):
    fade_all(0.75)
    pos = (t // (1000 // speed)) % (NUM_LEDS * 2)
    if pos >= NUM_LEDS:
        pos = NUM_LEDS * 2 - 1 - pos  # bounce
    buf[pos] = color


def p_twinkle(t):
    fade_all(0.90)
    if rnd(3) == 0:
        buf[rnd(NUM_LEDS)] = wheel(rnd(256))


def p_breathe(t, color=PURPLE, period=3000):
    k = (1 - math.cos(2 * math.pi * (t % period) / period)) / 2
    fill(scale(color, 0.08 + 0.92 * k))


def p_idle(t):
    """Credits on the meter, waiting for a spin: calm slow blue/gold breathe."""
    period = 4000
    k = (1 - math.cos(2 * math.pi * (t % period) / period)) / 2
    for i in range(NUM_LEDS):
        buf[i] = scale(BLUE if i % 2 else GOLD, 0.15 + 0.35 * k)


def p_coin(t):
    """Quick gold sparkle burst from the centre outwards."""
    fade_all(0.6)
    mid = NUM_LEDS // 2
    r = int(t * NUM_LEDS / (2 * COIN_FLASH_MS))
    for d in (-r, r):
        i = mid + d
        if 0 <= i < NUM_LEDS:
            buf[i] = WHITE if rnd(2) else GOLD


def p_spin(t):
    """Fast spinning rainbow segments, like reels in motion. Speeds up then holds."""
    speed = min(1.0, t / 800) * 6 + 2
    off = int(t * speed / 10)
    for i in range(NUM_LEDS):
        seg = ((i + off) // 4) % 6
        buf[i] = wheel(seg * 42) if seg % 2 == 0 else (0, 0, 0)


def p_win(t):
    """Gold flash with a white sparkle on top."""
    on = (t // 150) % 2 == 0
    fill(GOLD if on else (60, 30, 0))
    for _ in range(3):
        buf[rnd(NUM_LEDS)] = WHITE


def p_bigwin(t):
    """Rainbow strobe chase."""
    strobe = (t // 60) % 2 == 0
    off = t // 3
    for i in range(NUM_LEDS):
        c = wheel(i * 12 + off)
        buf[i] = c if strobe or i % 4 == 0 else (0, 0, 0)


def p_jackpot(t):
    """Alternating red/gold/white police-style wig-wag with full-strip bursts."""
    phase = (t // 250) % 4
    half = NUM_LEDS // 2
    if phase == 3:
        fill(WHITE)
        return
    a, b = (RED, GOLD) if phase % 2 == 0 else (GOLD, RED)
    for i in range(NUM_LEDS):
        buf[i] = a if i < half else b
    for _ in range(4):
        buf[rnd(NUM_LEDS)] = WHITE


def p_tilt(t):
    p_breathe(t, RED, 1200)


def p_door(t):
    """Door open: steady dim white work light."""
    fill((90, 90, 80))


ATTRACT_PLAYLIST = [p_rainbow, p_marquee, p_comet, p_twinkle, p_breathe]

# ---------------------------------------------------------------- state machine
# States, highest priority first. Door and tilt override everything until cleared.
S_DOOR, S_TILT, S_JACKPOT, S_BIGWIN, S_WIN, S_SPIN, S_COIN, S_IDLE, S_ATTRACT = (
    "DOOR", "TILT", "JACKPOT", "BIGWIN", "WIN", "SPIN", "COIN", "IDLE", "ATTRACT")

PATTERN_FOR = {
    S_DOOR: p_door, S_TILT: p_tilt, S_JACKPOT: p_jackpot, S_BIGWIN: p_bigwin,
    S_WIN: p_win, S_SPIN: p_spin, S_COIN: p_coin, S_IDLE: p_idle,
}
DURATION = {
    S_JACKPOT: JACKPOT_MS, S_BIGWIN: BIGWIN_MS, S_WIN: WIN_MS,
    S_SPIN: SPIN_MAX_MS, S_COIN: COIN_FLASH_MS,
}


class Show:
    def __init__(self, now):
        self.state = S_ATTRACT
        self.t0 = now
        self.last_activity = now - ATTRACT_AFTER_MS
        self.door = False
        self.tilt = False
        self.attract_idx = 0
        self.attract_t0 = now

    def enter(self, state, now):
        if state != self.state:
            print("state:", self.state, "->", state)
        self.state = state
        self.t0 = now
        if state == S_ATTRACT:
            self.attract_t0 = now

    def event(self, name, now):
        name = name.strip().lower()
        if not name:
            return
        print("event:", name)
        if name == "door":
            self.door = True
        elif name == "door_end":
            self.door = False
        elif name == "tilt":
            self.tilt = True
        elif name in ("tilt_end", "reset"):
            self.tilt = False
        elif name == "attract":
            self.last_activity = now - ATTRACT_AFTER_MS
            self.enter(S_ATTRACT, now)
            return
        elif name == "next":  # skip to next attract pattern
            self.attract_idx = (self.attract_idx + 1) % len(ATTRACT_PLAYLIST)
            self.attract_t0 = now
            return
        else:
            target = {"coin": S_COIN, "credit": S_COIN, "spin": S_SPIN,
                      "win": S_WIN, "bigwin": S_BIGWIN, "jackpot": S_JACKPOT,
                      "idle": S_IDLE}.get(name)
            if target is None:
                print("unknown event:", name)
                return
            self.last_activity = now
            # a small win must not cut short a bigger celebration already running
            rank = [S_JACKPOT, S_BIGWIN, S_WIN]
            if (target in rank and self.state in rank
                    and rank.index(target) > rank.index(self.state)):
                return
            # a coin during a celebration just extends activity, doesn't interrupt
            if target == S_COIN and self.state in rank:
                return
            self.enter(target, now)
        self.last_activity = now

    def update(self, now):
        # overrides
        if self.door:
            if self.state != S_DOOR:
                self.enter(S_DOOR, now)
            return
        if self.tilt:
            if self.state != S_TILT:
                self.enter(S_TILT, now)
            return
        if self.state in (S_DOOR, S_TILT):
            self.enter(S_IDLE, now)
        # timed states fall back to idle
        dur = DURATION.get(self.state)
        if dur is not None and time.ticks_diff(now, self.t0) > dur:
            self.enter(S_IDLE, now)
        # inactivity -> attract
        if (self.state == S_IDLE
                and time.ticks_diff(now, self.last_activity) > ATTRACT_AFTER_MS):
            self.enter(S_ATTRACT, now)

    def draw(self, now):
        if self.state == S_ATTRACT:
            if time.ticks_diff(now, self.attract_t0) > ATTRACT_PATTERN_MS:
                self.attract_idx = (self.attract_idx + 1) % len(ATTRACT_PLAYLIST)
                self.attract_t0 = now
            ATTRACT_PLAYLIST[self.attract_idx](time.ticks_diff(now, self.attract_t0))
        else:
            PATTERN_FOR[self.state](time.ticks_diff(now, self.t0))


# ---------------------------------------------------------------- inputs
class Input:
    def __init__(self, pin, name, mode):
        self.pin = machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_UP)
        self.name, self.mode = name, mode
        self.stable = self.pin.value()
        self.raw = self.stable
        self.changed_at = time.ticks_ms()

    def poll(self, now, emit):
        v = self.pin.value()
        if v != self.raw:
            self.raw = v
            self.changed_at = now
        elif v != self.stable and time.ticks_diff(now, self.changed_at) >= DEBOUNCE_MS:
            self.stable = v
            active = (v == 0)  # optocoupler pulls low when the machine signal is on
            if active:
                emit(self.name)
            elif self.mode == "level":
                emit(self.name + "_end")


def read_lines(src_read, pending):
    """Collect characters into lines; return completed lines."""
    out = []
    data = src_read()
    if data:
        for ch in data:
            if ch in "\r\n":
                if pending[0]:
                    out.append(pending[0])
                pending[0] = ""
            else:
                pending[0] += ch
    return out


def count_test():
    """LED ruler: dim white, every 10th red, every 50th blue, number 100/200 green.
    The last lit LED is the strip's real length. Count the red ones (tens) and add the rest."""
    ruler = neopixel.NeoPixel(machine.Pin(LED_PIN), COUNT_MAX)
    for i in range(COUNT_MAX):
        n = i + 1
        if n % 100 == 0:
            ruler[i] = (0, 60, 0)
        elif n % 50 == 0:
            ruler[i] = (0, 0, 60)
        elif n % 10 == 0:
            ruler[i] = (60, 0, 0)
        else:
            ruler[i] = (6, 6, 6)
    ruler.write()
    print("COUNT TEST: LED 10, 20, 30... red, 50/150/250 blue, 100/200 green. "
          "The last lit LED is your count. Set NUM_LEDS, then COUNT_TEST = False.")
    time.sleep_ms(20_000)
    for i in range(COUNT_MAX):
        ruler[i] = (0, 0, 0)
    ruler.write()


def main():
    if COUNT_TEST:
        count_test()
    now = time.ticks_ms()
    show_sm = Show(now)
    inputs = [Input(p, n, m) for p, (n, m) in INPUTS.items()]
    # level inputs already active at boot (door open on power-up)
    for inp in inputs:
        if inp.mode == "level" and inp.stable == 0:
            show_sm.event(inp.name, now)

    uart = None
    if USE_UART:
        try:
            uart = machine.UART(UART_ID, baudrate=UART_BAUD,
                                tx=machine.Pin(UART_TX), rx=machine.Pin(UART_RX))
        except Exception as e:
            print("UART off:", e)

    usb_pending, uart_pending = [""], [""]

    def usb_read():
        s = ""
        while _poll and len(s) < 64 and _poll.poll(0):
            s += sys.stdin.read(1)
        return s

    def uart_read():
        if uart and uart.any():
            try:
                return uart.read().decode()
            except Exception:
                return None
        return None

    frame_ms = 1000 // FPS
    print("Slot lights ready. Commands: coin spin win bigwin jackpot door door_end "
          "tilt reset idle attract next")
    while True:
        now = time.ticks_ms()
        emit = lambda n: show_sm.event(n, now)
        for inp in inputs:
            inp.poll(now, emit)
        for line in read_lines(usb_read, usb_pending):
            emit(line)
        for line in read_lines(uart_read, uart_pending):
            emit(line)
        show_sm.update(now)
        show_sm.draw(now)
        show()
        spent = time.ticks_diff(time.ticks_ms(), now)
        if spent < frame_ms:
            time.sleep_ms(frame_ms - spent)


main()
```

# Source: uno/uno_input_bridge/uno_input_bridge.ino

```cpp
// Optional Arduino Uno input helper for the slot machine light show.
//
// Use this if you want more inputs, 5 V-tolerant inputs, or to keep the Pico
// right next to the LEDs while the Uno sits by the machine's wiring.
// The Uno watches the optocoupler outputs and sends one word per line to the
// Pico at 9600 baud, e.g. "coin\n". The Pico treats these exactly like its own inputs.
//
// Wiring: Uno TX (D1) -> 1k -> Pico GP1, with 2k from GP1 to GND (5 V -> 3.3 V divider).
//         Uno GND -> Pico GND.
// Note: D1 is also the USB serial line, so unplug the Pico wire while uploading,
//       and the words also show in the Uno's Serial Monitor for testing.

struct In {
  uint8_t pin;
  const char *name;
  bool level;          // true: send name on active and name_end on release
  bool stable;
  bool raw;
  unsigned long changedAt;
};

// Active LOW (optocoupler output pulls the pin to GND).
In inputs[] = {
  {2, "coin",    false},
  {3, "spin",    false},
  {4, "win",     false},
  {5, "bigwin",  false},
  {6, "jackpot", false},
  {7, "door",    true},
  {8, "tilt",    true},
};
const uint8_t N = sizeof(inputs) / sizeof(inputs[0]);
const unsigned long DEBOUNCE_MS = 30;

void setup() {
  Serial.begin(9600);
  for (uint8_t i = 0; i < N; i++) {
    pinMode(inputs[i].pin, INPUT_PULLUP);
    inputs[i].stable = inputs[i].raw = digitalRead(inputs[i].pin);
    inputs[i].changedAt = millis();
    if (inputs[i].level && inputs[i].stable == LOW) {
      Serial.println(inputs[i].name);   // e.g. door already open at power-up
    }
  }
}

void loop() {
  unsigned long now = millis();
  for (uint8_t i = 0; i < N; i++) {
    In &in = inputs[i];
    bool v = digitalRead(in.pin);
    if (v != in.raw) {
      in.raw = v;
      in.changedAt = now;
    } else if (v != in.stable && now - in.changedAt >= DEBOUNCE_MS) {
      in.stable = v;
      if (v == LOW) {
        Serial.println(in.name);
      } else if (in.level) {
        Serial.print(in.name);
        Serial.println("_end");
      }
    }
  }
}
```
