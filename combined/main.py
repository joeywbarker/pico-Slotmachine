# main.py  -  ONE-PICO SLOT MACHINE: 3 servo reels + LED light show (MicroPython)
#
#   START            -> reels spin, lights play the spin show
#   STOP 1/2/3       -> stops that reel (the lights flash as each one stops)
#   PAYOUT / line-up -> just-for-fun payout: reels wiggle, jackpot light show,
#                       optional novelty motor. No money, credits or odds.
#
# Control it from a phone (Pico Flasher > Code > MicroPython > Send) or Thonny by typing:
#   start  stop1  stop2  stop3  payout
#   show rainbow | marquee | comet | twinkle | breathe | auto     (pick the attract show)
#   speed 450   brightness 0.5   coin  win  bigwin  jackpot  attract  next  idle
#
# Save this file to the Pico as "main.py" so it runs on power-up.

from machine import Pin, PWM
import random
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
LED_PIN = 15             # GP15 -> 330 ohm resistor -> LED strip DIN (via level shifter)
NUM_LEDS = 100           # total LEDs on the strip (run the count test to find the real number)
COUNT_TEST = False       # at power-up, show an LED ruler for 20 s. Set False once NUM_LEDS is right.
COUNT_MAX = 300          # the ruler drives this many LEDs so it can't come up short
BRIGHTNESS = 0.15        # 0.0-1.0 global cap. 0.15 is safe on a phone charger; raise it (or use the app slider) with a 5V 4A+ supply.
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
    # Optional extra signals (button or optocoupler to G, active LOW). Free pins: GP3, GP4, GP5, GP13, GP14, GP16-GP22.
    # 13: ("coin", "edge"),     # coin switch
    # 14: ("door", "level"),    # cabinet door switch
}
DEBOUNCE_MS = 30

# Optional UART from the Arduino Uno helper (Uno TX -> divider -> GP1).
USE_UART = False             # Uno helper not needed on the one-Pico build
UART_ID, UART_TX, UART_RX, UART_BAUD = 1, 20, 21, 9600  # UART1, RX on GP21

# Timings (ms)
ATTRACT_AFTER_MS = 45_000      # no activity this long -> attract mode
ATTRACT_PATTERN_MS = 15_000    # how long each attract pattern runs
SPIN_MAX_MS = 60_000           # spin show runs while reels spin (safety limit)
WIN_MS = 4_000
BIGWIN_MS = 10_000
JACKPOT_MS = 8_000             # payout / jackpot show length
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
                      "payout": S_JACKPOT,  # just-for-fun payout from the reels Pico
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



# ================================================================= REELS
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
# How far from neutral to drive when spinning (bigger = faster). Around 400-500
# is full speed for most 360 servos; past that they don't get faster.
# Use a negative number to spin the other way. Change it live by typing "speed 450".
SPIN_OFFSET_US = 450
# Give each reel a slightly different speed so they don't look identical.
SPEED_VARIATION_US = (0, 20, -20)
# Real-reel feel: a short kick backwards, a quick ramp to full speed, a fast
# slow-down when stopped and a little bounce back as it lands. 0 turns a step off.
WINDUP_MS = 120                 # backwards "wind-up" before the spin
SPINUP_MS = 250                 # time to reach full speed
SLOWDOWN_MS = 60                # quick snap stop after its STOP is pressed (real reels stop fast)
BOUNCE_MS = 60                  # short reverse "brake" kick as the reel lands

# --- positional (180) servos ---
# The reel jumps through these angles while "spinning" and stops on one.
# Six symbols spread over 0-150 degrees = one symbol every 30 degrees.
SYMBOL_ANGLES = (0, 30, 60, 90, 120, 150)
STEP_MS = 90                    # time on each symbol while spinning (smaller = faster)
MIN_US, MAX_US = 500, 2500      # pulse for 0 and 180 degrees (MG90S typical)

# --- just-for-fun payout -------------------------------------------------
# A novelty celebration only: no money, credits or odds. It fires when the
# PAYOUT button is pressed, or (positional mode) when all three reels stop on
# the same symbol. It wiggles the reels, can tell the lights Pico to play its
# jackpot show, and can switch on a small motor (candy / token dispenser).
PAYOUT_ENABLED = True
PAYOUT_BUTTON_PIN = 10          # GP10 -> button to G. None = no button.
PAYOUT_ON_LINE_UP = True        # pay out when all reels land on the same symbol (positional mode only)
PAYOUT_OUT_PIN = 11             # GP11 -> transistor/MOSFET/relay for a novelty motor. None = unused.
PAYOUT_OUT_MS = 1500            # how long that output stays on
LIGHTS_SIGNAL_PIN = None        # one-Pico build: the lights are told directly, no wire needed
LIGHTS_SIGNAL_MS = 300          # pulled LOW this long to trigger the lights
PAYOUT_WIGGLE = True            # reels do a little happy dance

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
    """360 degree servo with a slot-machine feel: wind-up, spin-up, spin,
    slow-down, bounce. Speed is a pulse offset from the neutral (stopped) pulse."""

    def __init__(self, index):
        self.index = index
        self.servo = Servo(SERVO_PINS[index])
        self.neutral = NEUTRAL_US[index]
        self.set_speed(SPIN_OFFSET_US)
        self.spinning = False
        self.started_at = None
        self.stopping_since = None
        self.servo.pulse_us(self.neutral)

    def set_speed(self, offset):
        self.spin_us = self.neutral + offset + SPEED_VARIATION_US[self.index]
        self.sign = 1 if offset >= 0 else -1

    def start(self):
        self.spinning = True
        self.stopping_since = None
        self.started_at = time.ticks_ms()
        self.update()

    def stop(self):
        if self.spinning:
            self.spinning = False
            self.started_at = None
            self.stopping_since = time.ticks_ms()

    def update(self):
        now = time.ticks_ms()
        full = self.spin_us - self.neutral
        if self.spinning and self.started_at is not None:
            t = time.ticks_diff(now, self.started_at)
            if t < WINDUP_MS:
                self.servo.pulse_us(self.neutral - self.sign * 120)   # little kick backwards
            elif t < WINDUP_MS + SPINUP_MS:
                k = (t - WINDUP_MS) / SPINUP_MS                       # 0 -> 1
                self.servo.pulse_us(self.neutral + full * k)
            else:
                self.servo.pulse_us(self.spin_us)
                self.started_at = None                                # at full speed
            return
        if self.stopping_since is None:
            return
        t = time.ticks_diff(now, self.stopping_since)
        if t < SLOWDOWN_MS:
            k = 1 - t / SLOWDOWN_MS                                   # 1 -> 0
            self.servo.pulse_us(self.neutral + full * k * k)          # eases off fast, then settles
        elif t < SLOWDOWN_MS + BOUNCE_MS:
            self.servo.pulse_us(self.neutral - self.sign * 100)       # bounce back as it lands
        else:
            self.servo.pulse_us(self.neutral)
            self.stopping_since = None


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


class Payout:
    """Just-for-fun payout: wiggle, lights signal and an optional motor pulse."""

    def __init__(self, reels):
        self.reels = reels
        self.out = Pin(PAYOUT_OUT_PIN, Pin.OUT, value=0) if PAYOUT_OUT_PIN is not None else None
        self.signal = Pin(LIGHTS_SIGNAL_PIN, Pin.OUT, value=1) if LIGHTS_SIGNAL_PIN is not None else None
        self.out_until = None
        self.signal_until = None

    def fire(self, reason):
        print("PAYOUT!", reason)
        now = time.ticks_ms()
        lights_event("payout")
        if self.signal:
            self.signal.value(0)                        # active LOW, like the machine inputs
            self.signal_until = time.ticks_add(now, LIGHTS_SIGNAL_MS)
        if self.out:
            self.out.value(1)
            self.out_until = time.ticks_add(now, PAYOUT_OUT_MS)
        if PAYOUT_WIGGLE:
            self.wiggle()

    def wiggle(self):
        # About 1 second. Positional reels nod around their symbol;
        # continuous reels rock back and forth and end at neutral.
        for n in range(6):
            for r in self.reels:
                if isinstance(r, PositionalReel):
                    base = SYMBOL_ANGLES[r.symbol]
                    r.servo.angle(base + (10 if n % 2 == 0 else -10))
                else:
                    r.servo.pulse_us(r.neutral + (120 if n % 2 == 0 else -120))
            pause(150)
        for r in self.reels:
            if isinstance(r, PositionalReel):
                r.servo.angle(SYMBOL_ANGLES[r.symbol])
            else:
                r.servo.pulse_us(r.neutral)

    def update(self):
        now = time.ticks_ms()
        if self.signal_until is not None and time.ticks_diff(now, self.signal_until) >= 0:
            self.signal.value(1)
            self.signal_until = None
        if self.out_until is not None and time.ticks_diff(now, self.out_until) >= 0:
            self.out.value(0)
            self.out_until = None




# ---------------------------------------------------------------- one-Pico glue
SHOWS = {"rainbow": p_rainbow, "marquee": p_marquee, "comet": p_comet,
         "twinkle": p_twinkle, "breathe": p_breathe}
REEL_FLASH_MS = 150             # white flash when a reel stops
DEFAULT_PLAYLIST = list(ATTRACT_PLAYLIST)

_show = None
_flash_at = [None]
_last_frame = [0]


def lights_event(name):
    if _show:
        _show.event(name, time.ticks_ms())


def draw_frame(force=False):
    """Draws one LED frame if it's due (FPS). Called from the main loop and during the wiggle."""
    now = time.ticks_ms()
    if not force and time.ticks_diff(now, _last_frame[0]) < 1000 // FPS:
        return
    _last_frame[0] = now
    _show.update(now)
    _show.draw(now)
    if _flash_at[0] is not None:
        age = time.ticks_diff(now, _flash_at[0])
        if age < REEL_FLASH_MS:
            k = 1 - age / REEL_FLASH_MS
            for i in range(NUM_LEDS):
                c = buf[i]
                buf[i] = (clamp(c[0] + (255 - c[0]) * k), clamp(c[1] + (255 - c[1]) * k),
                          clamp(c[2] + (255 - c[2]) * k))
        else:
            _flash_at[0] = None
    show()


def pause(ms):
    """Sleep without freezing the lights."""
    end = time.ticks_add(time.ticks_ms(), ms)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        draw_frame()
        time.sleep_ms(LOOP_MS)


def command(word, reels, start, stop, payout):
    parts = word.split()
    if not parts:
        return
    cmd = parts[0]
    if cmd == "start":
        start()
    elif cmd in ("stop1", "stop2", "stop3"):
        stop(int(cmd[-1]) - 1)
    elif cmd == "payout":
        if payout:
            payout.fire("command")
    elif cmd == "show" and len(parts) > 1:
        name = parts[1]
        ATTRACT_PLAYLIST[:] = DEFAULT_PLAYLIST if name == "auto" else ([SHOWS[name]] if name in SHOWS else ATTRACT_PLAYLIST)
        if name != "auto" and name not in SHOWS:
            print("shows:", " ".join(SHOWS), "auto")
            return
        _show.attract_idx = 0
        lights_event("attract")
        print("show:", name)
    elif cmd == "speed" and len(parts) > 1:
        try:
            v = int(parts[1])
            for r in reels:
                if isinstance(r, ContinuousReel):
                    r.set_speed(v)
                    if r.spinning and r.started_at is None:
                        r.servo.pulse_us(r.spin_us)
                else:
                    globals()["STEP_MS"] = max(20, v)
            print("speed:", v)
        except ValueError:
            print("speed takes a number, e.g. speed 450 (360 servos) or speed 60 (ms per step, 180 servos)")
    elif cmd == "brightness" and len(parts) > 1:
        global BRIGHTNESS
        try:
            BRIGHTNESS = max(0.0, min(1.0, float(parts[1])))
            print("brightness:", BRIGHTNESS)
        except ValueError:
            print("brightness takes a number from 0 to 1")
    else:
        lights_event(word)          # coin, win, bigwin, jackpot, attract, next, idle, door...


def main():
    global _show
    if COUNT_TEST:
        count_test()
    _show = Show(time.ticks_ms())
    inputs = [Input(p, n, m) for p, (n, m) in INPUTS.items()]
    uart = None
    if USE_UART:
        try:
            uart = machine.UART(UART_ID, baudrate=UART_BAUD, tx=machine.Pin(UART_TX), rx=machine.Pin(UART_RX))
        except Exception as e:
            print("UART off:", e)

    Reel = ContinuousReel if SERVO_MODE == "continuous" else PositionalReel
    reels = [Reel(i) for i in range(3)]
    start_btn = Button(START_PIN)
    stop_btns = [Button(p) for p in STOP_PINS]
    payout = Payout(reels) if PAYOUT_ENABLED else None
    payout_btn = Button(PAYOUT_BUTTON_PIN) if payout and PAYOUT_BUTTON_PIN is not None else None
    state = {"round": False}
    usb_pending, uart_pending = [""], [""]

    def start():
        print("START")
        state["round"] = True
        lights_event("spin")
        for r in reels:
            r.start()

    def stop(i):
        if not reels[i].spinning:
            return
        print("STOP reel", i + 1)
        reels[i].stop()
        _flash_at[0] = time.ticks_ms()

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

    print("Slot machine ready (%s servos, %d LEDs). Press START." % (SERVO_MODE, NUM_LEDS))
    print("Commands: start stop1 stop2 stop3 payout speed <n> | show rainbow/marquee/comet/twinkle/breathe/auto | brightness 0.5")
    if payout and PAYOUT_ON_LINE_UP and SERVO_MODE == "continuous":
        print("Note: line-up payout needs positional servos (360 servos can't tell where they stopped).")

    try:
        while True:
            now = time.ticks_ms()
            if start_btn.pressed():
                start()
            for i, b in enumerate(stop_btns):
                if b.pressed():
                    stop(i)
            for inp in inputs:
                inp.poll(now, lights_event)
            for line in read_lines(usb_read, usb_pending):
                command(line.strip().lower(), reels, start, stop, payout)
            for line in read_lines(uart_read, uart_pending):
                lights_event(line)
            for r in reels:
                r.update()
            if payout:
                if payout_btn and payout_btn.pressed():
                    payout.fire("button")
                payout.update()
            # Round over: check for a line-up, otherwise calm the lights down.
            if state["round"] and not any(r.spinning for r in reels):
                state["round"] = False
                if payout and PAYOUT_ON_LINE_UP and SERVO_MODE == "positional" and all_lined_up(reels):
                    payout.fire("all reels lined up")
                else:
                    lights_event("idle")
            draw_frame()
            time.sleep_ms(LOOP_MS)
    except KeyboardInterrupt:
        for r in reels:
            r.spinning = False
            if isinstance(r, ContinuousReel):
                r.servo.pulse_us(r.neutral)
        time.sleep_ms(100)
        for r in reels:
            r.servo.off()
        if payout and payout.out:
            payout.out.value(0)
        fill((0, 0, 0))
        show()
        print("Stopped.")


def all_lined_up(reels):
    return all(r.symbol == reels[0].symbol for r in reels)


main()
