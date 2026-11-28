# main.py  -  ONE-PICO SLOT MACHINE: 3 servo reels + LED light show (MicroPython)
#
# Two ways to play:
#   APP MODE (phone app talking to the Pico): START spins all reels, STOP 1/2/3 stop them,
#     PAYOUT plays the just-for-fun payout, exactly as before.
#   PACHISLO MODE (no app for a few seconds, or "mode pachislo"): a stand-alone skill-stop game.
#     BET (old START) inserts play tokens and bets 1-3, MAX BET bets 3, the LEVER spins
#     (or hold BET / press BET again at 3), STOP 1/2/3 stop each reel, then the lights show
#     WIN / REGULAR BONUS / BIG BONUS / LOSS. CASH OUT (old PAYOUT) empties the credit meter.
#     Credits are pretend play tokens: no money, nothing to buy, just a decorative novelty.
#
# All GPIO pins are in the PIN MAP block just below the imports.
#
# The Pico Slot phone app (or Thonny / Pico Flasher's Send box) sends these words, one per line.
# The cabinet buttons keep working at the same time.
#   spin            all stopped reels start        (old name "start" still works)
#   stop            all reels stop                 (also "stopall")
#   spin1 spin2 spin3   start one reel             (also "start1".."start3")
#   stop1 stop2 stop3   stop one reel
#   speed 60        spin speed in percent, 1-100, changes live while spinning
#   payout   status   ping
#   show rainbow | marquee | comet | twinkle | breathe | auto     (pick the attract show)
#   brightness 0.5   coin  win  bigwin  jackpot  attract  next  idle
#   leds 230        how many LEDs the strip has (saved on the Pico in leds.txt)
#   ruler           LED ruler for 30 s to count them ("ruler off" ends it)
#   mode auto | app | pachislo      who owns the cabinet buttons (auto = pachislo when no app)
#   bet  maxbet  lever  cashout  reset  odds 1-6  game     pachislo buttons / status
#   pins            list the pin map;  pinmap led=15 lever=3 ... (saves pins.json, restarts)
#   preset save NAME TYPE SPEED RRGGBB RRGGBB RRGGBB  |  preset try TYPE SPEED c1 c2 c3
#   preset play NAME | preset use SLOT NAME|none | preset del NAME | preset list
#     TYPE = solid breathe chase comet strobe rainbow sparkle wipe gradient, SPEED 1-100
#     SLOT = attract idle bet spin reach win reg big bonus loss
#
# Every command is answered with "ok <command>" (or "error ..."), and reel changes are reported as
# "REELS <1|0> <1|0> <1|0> SPEED <pct>" (1 = spinning), so the app can show what really happens.
# The game reports "GAME <state> <credits> <bet> <games> <bonus games left> <odds> <mode>".
#
# Save this file to the Pico as "main.py" so it runs on power-up.

from machine import Pin, PWM
import random
import time
import math
import sys
import machine
import neopixel
import json

try:
    import select
    _poll = select.poll()
    _poll.register(sys.stdin, select.POLLIN)
except Exception:
    _poll = None

# ================================================================ PIN MAP  (edit pins here)
# Every GPIO the machine uses. Buttons/switches go from the pin to G (GND), internal pull-up,
# so a pin with nothing wired just reads "not pressed". None = not used.
# The app's "Pin map" saves pins.json on the Pico, which wins over this table.
# Free on the Waveshare RP2040-Zero and the Pico: GP12, GP13, GP14, GP26, GP27, GP28, GP29.
PINS = {
    "led":     15,   # LED strip DIN (through a 330 ohm resistor / level shifter)
    "servo1":   0,   # reel 1 MG90S signal (orange)
    "servo2":   1,   # reel 2
    "servo3":   2,   # reel 3
    "bet":      6,   # was START: insert play token / BET 1-3 (hold = pull lever)
    "stop1":    7,   # skill-stop buttons
    "stop2":    8,
    "stop3":    9,
    "cashout": 10,   # was PAYOUT: cash-out / cancel bet
    "motor":   11,   # output: novelty hopper motor through a MOSFET/relay
    "lever":    3,   # NEW: spin lever / knob microswitch
    "maxbet":   4,   # NEW: MAX BET button
    "reset":    5,   # NEW: door-key reset switch (hold 3 s = change odds level)
}
PINS_FILE = "pins.json"
_PIN_DEFAULTS = dict(PINS)
try:
    with open(PINS_FILE) as _f:
        for _k, _v in json.load(_f).items():
            if _k in PINS:
                PINS[_k] = _v
except Exception:
    pass

LED_PIN = PINS["led"]
SERVO_PINS = (PINS["servo1"], PINS["servo2"], PINS["servo3"])
START_PIN = PINS["bet"]
STOP_PINS = (PINS["stop1"], PINS["stop2"], PINS["stop3"])
PAYOUT_BUTTON_PIN = PINS["cashout"]
PAYOUT_OUT_PIN = PINS["motor"]

# ---------------------------------------------------------------- CONFIG
NUM_LEDS = 200           # LEDs on the strip. The app's "LED count" (or typing "leds 230") overrides this and
                         # remembers it in leds.txt on the Pico, so you don't need to edit this line.
MAX_LEDS = 1000
COUNT_TEST = False       # at power-up, show an LED ruler for 20 s. (Or tap "Show ruler" in the app / type "ruler".)
COUNT_MAX = 400          # the ruler drives this many LEDs so it can't come up short
BRIGHTNESS = 0.15        # 0.0-1.0 global cap. 0.15 is safe on a phone charger; raise it (or use the app slider) with a 5V 4A+ supply.
FPS = 50
VERSION = 4              # the app checks this with "ping" -> "HELLO picoslot 4"
LEDS_FILE = "leds.txt"

try:                     # LED count saved by the app
    with open(LEDS_FILE) as _f:
        NUM_LEDS = max(1, min(MAX_LEDS, int(_f.read().strip())))
except Exception:
    pass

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


# ---- Pachislo shows
def p_attract(t):
    """Pachislo attract: two red/gold chases running opposite ways over a slow rainbow, with sparkles."""
    a = (t // 40) % 12
    b = (NUM_LEDS - (t // 55)) % 12
    off = t // 30
    for i in range(NUM_LEDS):
        if i % 12 == a:
            buf[i] = RED
        elif (i + 6) % 12 == b:
            buf[i] = GOLD
        else:
            buf[i] = scale(wheel(i * 2 + off), 0.12)
    if rnd(4) == 0:
        buf[rnd(NUM_LEDS)] = WHITE


def p_bet(t):
    """Bet lamps: the strip fills a third per credit bet (1-3), the lit part pulses."""
    n = _game.bet if _game else 1
    lit = NUM_LEDS * max(1, n) // MAX_BET
    k = 0.55 + 0.45 * math.sin(t / 120)
    col = (GREEN, GOLD, RED)[max(1, n) - 1]
    for i in range(NUM_LEDS):
        buf[i] = scale(col, k) if i < lit else (8, 6, 2)
    if t < 160:                                    # token-drop flash
        fill(WHITE)


def p_spinchase(t):
    """Spin chase: three coloured comets racing round, speeding up over the first second."""
    fade_all(0.7)
    v = 0.05 + min(1.0, t / 1000) * 0.25            # LEDs per ms
    pos = int(t * v)
    for k, c in enumerate((RED, GOLD, BLUE)):
        p = (pos + k * NUM_LEDS // 3) % NUM_LEDS
        buf[p] = c
        buf[p - 1] = scale(c, 0.6)


def p_reach(t):
    """'Reach' tension: two reels down and a bonus may be coming. Fast red/gold heartbeat."""
    k = (t % 400) / 400
    beat = 1 - k * 2 if k < 0.5 else 0.1
    fill(scale(RED if (t // 400) % 2 else GOLD, 0.15 + 0.85 * max(0, beat)))


def p_winstrobe(t):
    """Standard win: white strobe that settles into gold."""
    if t < 1200:
        fill(WHITE if (t // 50) % 2 == 0 else (0, 0, 0))
    else:
        p_win(t)


def p_reg(t):
    """Regular bonus: blue/white sweeping wipe with sparkles."""
    e = (t // 6) % (NUM_LEDS * 2)                  # fill, then empty
    for i in range(NUM_LEDS):
        on = i < e if e < NUM_LEDS else i >= e - NUM_LEDS
        buf[i] = BLUE if on else (0, 0, 40)
    for _ in range(3):
        buf[rnd(NUM_LEDS)] = WHITE


def p_bonusjackpot(t):
    """Big bonus jackpot: full rainbow spin, centre fireworks and white bursts."""
    off = t // 2
    for i in range(NUM_LEDS):
        buf[i] = wheel(i * 768 // NUM_LEDS + off)
    if (t // 500) % 4 == 3:
        fill(WHITE if (t // 60) % 2 == 0 else GOLD)
    mid = NUM_LEDS // 2
    r = (t // 8) % (NUM_LEDS // 2 + 1)
    for d in (-r, r - 1):
        if 0 <= mid + d < NUM_LEDS:
            buf[mid + d] = WHITE


def p_bonusgame(t):
    """Bonus games in progress: gold marquee with a rainbow running light."""
    p_marquee(t)
    p = (t // 10) % NUM_LEDS
    for k in range(8):
        buf[(p + k) % NUM_LEDS] = wheel(k * 32 + t // 4)


def p_loss(t):
    """Loss: a quick dim red fade, then calm."""
    if t < 600:
        fill(scale(RED, 0.4 * (1 - t / 600)))
    else:
        p_idle(t)


def p_odds(t):
    """Odds level shown as 1-6 lit blocks (after holding RESET)."""
    n = _game.odds if _game else 1
    blk = max(1, NUM_LEDS // 6)
    for i in range(NUM_LEDS):
        buf[i] = PURPLE if i // blk < n and i % blk < blk - 2 else (0, 0, 0)


# ---- custom patterns from the app's pattern editor
# A preset is (type, speed 1-100, [c1, c2, c3]). The app's preview uses the same maths.
PRESET_TYPES = ("solid", "breathe", "chase", "comet", "strobe", "rainbow", "sparkle", "wipe", "gradient")


def mix(a, b, k):
    return (clamp(a[0] + (b[0] - a[0]) * k), clamp(a[1] + (b[1] - a[1]) * k), clamp(a[2] + (b[2] - a[2]) * k))


def p_custom(t, pr):
    typ, sp, c = pr
    v = 0.2 + sp / 25                               # 0.24 (slow) .. 4.2 (fast)
    n = NUM_LEDS
    if typ == "solid":
        fill(c[0])
    elif typ == "breathe":
        per = int(4000 / v)
        k = (1 - math.cos(2 * math.pi * (t % per) / per)) / 2
        fill(scale(c[(t // per) % 3], 0.05 + 0.95 * k))
    elif typ == "chase":
        off = int(t * v / 40)
        for i in range(n):
            buf[i] = c[((i + off) // 3) % 3]
    elif typ == "comet":
        fade_all(0.8)
        pos = int(t * v / 20)
        for k in range(3):
            buf[(pos + k * n // 3) % n] = c[k]
    elif typ == "strobe":
        ph = (t // (int(400 / v) + 40)) % 6
        fill(c[ph // 2] if ph % 2 == 0 else (0, 0, 0))
    elif typ == "rainbow":
        off = int(t * v / 8)
        for i in range(n):
            buf[i] = wheel(i * 256 // n + off)
    elif typ == "sparkle":
        fade_all(0.85)
        for _ in range(1 + sp // 25):
            buf[rnd(n)] = c[rnd(3)]
    elif typ == "wipe":
        per = int(3000 / v)
        ph = (t // per) % 3
        edge = (t % per) * n // per
        for i in range(n):
            buf[i] = c[ph] if i < edge else c[(ph + 2) % 3]
    else:                                           # gradient: c1 -> c2 -> c3 -> c1, scrolling
        off = t * v / 30
        for i in range(n):
            x = ((i + off) * 3 / n) % 3
            j = int(x)
            buf[i] = mix(c[j], c[(j + 1) % 3], x - j)


ATTRACT_PLAYLIST = [p_attract, p_rainbow, p_marquee, p_comet, p_twinkle, p_breathe]

# ---------------------------------------------------------------- state machine
# States, highest priority first. Door and tilt override everything until cleared.
S_DOOR, S_TILT, S_JACKPOT, S_BIGWIN, S_WIN, S_SPIN, S_COIN, S_IDLE, S_ATTRACT = (
    "DOOR", "TILT", "JACKPOT", "BIGWIN", "WIN", "SPIN", "COIN", "IDLE", "ATTRACT")
S_BET, S_REACH, S_REG, S_BIG, S_BONUS, S_LOSS, S_ODDS = (
    "BET", "REACH", "REG", "BIG", "BONUS", "LOSS", "ODDS")

PATTERN_FOR = {
    S_DOOR: p_door, S_TILT: p_tilt, S_JACKPOT: p_jackpot, S_BIGWIN: p_bigwin,
    S_WIN: p_winstrobe, S_SPIN: p_spinchase, S_COIN: p_coin, S_IDLE: p_idle,
    S_BET: p_bet, S_REACH: p_reach, S_REG: p_reg, S_BIG: p_bonusjackpot,
    S_BONUS: p_bonusgame, S_LOSS: p_loss, S_ODDS: p_odds,
}
DURATION = {
    S_JACKPOT: JACKPOT_MS, S_BIGWIN: BIGWIN_MS, S_WIN: WIN_MS,
    S_SPIN: SPIN_MAX_MS, S_COIN: COIN_FLASH_MS, S_REACH: SPIN_MAX_MS,
    S_REG: 6_000, S_BIG: 10_000, S_LOSS: 1_500, S_ODDS: 2_500, S_BONUS: SPIN_MAX_MS,
}
# Which custom-preset slot each light state uses (set with "preset use SLOT NAME").
SLOT_FOR = {S_ATTRACT: "attract", S_IDLE: "idle", S_BET: "bet", S_SPIN: "spin", S_REACH: "reach",
            S_WIN: "win", S_REG: "reg", S_BIG: "big", S_BONUS: "bonus", S_LOSS: "loss"}
PRESETS = {}      # name -> (type, speed, [c1, c2, c3]), saved in presets.json
USES = {}         # slot -> preset name
_try = [None]     # "preset try ..." pattern playing instead of the attract show
_game = None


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
                      "idle": S_IDLE, "bet": S_BET, "reach": S_REACH, "reg": S_REG,
                      "big": S_BIG, "bonus": S_BONUS, "loss": S_LOSS, "odds": S_ODDS}.get(name)
            if target is None:
                print("unknown event:", name)
                return
            self.last_activity = now
            # a small win must not cut short a bigger celebration already running
            rank = [S_JACKPOT, S_BIG, S_BIGWIN, S_REG, S_WIN]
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
        t = time.ticks_diff(now, self.t0)
        if self.state == S_ATTRACT and _try[0]:
            p_custom(time.ticks_diff(now, self.attract_t0), _try[0])
            return
        pr = PRESETS.get(USES.get(SLOT_FOR.get(self.state)))
        if pr:
            p_custom(t, pr)
        elif self.state == S_ATTRACT:
            if time.ticks_diff(now, self.attract_t0) > ATTRACT_PATTERN_MS:
                self.attract_idx = (self.attract_idx + 1) % len(ATTRACT_PLAYLIST)
                self.attract_t0 = now
            ATTRACT_PLAYLIST[self.attract_idx](time.ticks_diff(now, self.attract_t0))
        else:
            PATTERN_FOR[self.state](t)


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


def set_leds(n, save=True):
    """Change the LED count live (and remember it in leds.txt)."""
    global NUM_LEDS, np, buf
    n = max(1, min(MAX_LEDS, n))
    blank = neopixel.NeoPixel(machine.Pin(LED_PIN), max(n, NUM_LEDS, COUNT_MAX))
    blank.write()                                   # all off, including LEDs past the new end
    NUM_LEDS = n
    ZONES["all"] = (0, n)
    np = neopixel.NeoPixel(machine.Pin(LED_PIN), n)
    buf = [(0, 0, 0)] * n
    if save:
        with open(LEDS_FILE, "w") as f:
            f.write(str(n))


_ruler_until = [None]


def ruler_on(ms=30_000):
    """LED ruler while the program keeps running (reels and commands still work)."""
    draw_ruler()
    _ruler_until[0] = time.ticks_add(time.ticks_ms(), ms)
    print("RULER on: every 10th LED red, 50th blue, 100th green. The last lit LED is your count "
          "(up to %d). Then set the LED count." % COUNT_MAX)


def ruler_off():
    if _ruler_until[0] is not None:
        _ruler_until[0] = None
        neopixel.NeoPixel(machine.Pin(LED_PIN), COUNT_MAX).write()
        print("RULER off")


def draw_ruler():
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

# (servo and button pins are in the PIN MAP at the top)

# --- continuous (360) servos ---
# Pulse width in microseconds where the servo stands still. Nominally 1500,
# but every cheap 360 servo is a little different. If a reel creeps when it
# should be stopped, nudge its value up or down by 5-10 until it stays still.
NEUTRAL_US = [1500, 1500, 1500]
# How far from neutral to drive at 100% speed. Around 400-500 is full speed for most
# 360 servos. Use a negative number to spin the other way.
SPIN_OFFSET_US = 450
# Speed in percent (1-100), changed live by the app's slider or by typing "speed 60".
# Cheap 360 servos only change speed close to neutral and are flat-out by about 200-250 us,
# so the percent is mapped on a curve: 50% is a clearly slower reel, not nearly full speed.
SPEED_PCT = 100
SLOWEST_US = 35                 # pulse offset at 1%: just above the servo's dead band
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
PAYOUT_ON_LINE_UP = True        # pay out when all reels land on the same symbol (positional mode only)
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
        self.pin = Pin(pin_no, Pin.IN, Pin.PULL_UP) if pin_no is not None else None
        self.stable = self.pin.value() if self.pin else 1
        self.last_raw = self.stable
        self.changed_at = time.ticks_ms()
        self.down_at = None          # when the current press started
        self.hold_fired = False

    def pressed(self):
        if self.pin is None:
            return False
        raw = self.pin.value()
        now = time.ticks_ms()
        if raw != self.last_raw:
            self.last_raw = raw
            self.changed_at = now
            return False
        if raw != self.stable and time.ticks_diff(now, self.changed_at) >= DEBOUNCE_MS:
            self.stable = raw
            self.down_at = now if raw == 0 else None
            self.hold_fired = False
            return raw == 0          # 0 = pressed (pulled to GND)
        return False

    def held(self, ms):
        """True once when the button has been held down for ms (call pressed() every loop first)."""
        if self.down_at is None or self.hold_fired or time.ticks_diff(time.ticks_ms(), self.down_at) < ms:
            return False
        self.hold_fired = True
        return True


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
        self.set_speed(speed_offset(SPEED_PCT))
        self.spinning = False
        self.started_at = None
        self.stopping_since = None
        self.servo.pulse_us(self.neutral)

    def set_speed(self, offset):
        # the per-reel variation shrinks with the speed so a slow reel never lands in the dead band
        vary = SPEED_VARIATION_US[self.index] * abs(offset) // max(1, abs(SPIN_OFFSET_US))
        self.spin_us = self.neutral + offset + vary
        self.sign = 1 if offset >= 0 else -1

    def start(self):
        if self.spinning:
            return False
        self.spinning = True
        self.stopping_since = None
        self.started_at = time.ticks_ms()
        self.update()
        return True

    def stop(self):
        if not self.spinning:
            return False
        self.spinning = False
        self.started_at = None
        self.stopping_since = time.ticks_ms()
        return True

    def update(self):
        now = time.ticks_ms()
        full = self.spin_us - self.neutral
        if self.spinning and self.started_at is not None:
            t = time.ticks_diff(now, self.started_at)
            if t < WINDUP_MS:
                self.servo.pulse_us(self.neutral - self.sign * 120)   # little kick backwards
                return
            if t < WINDUP_MS + SPINUP_MS:
                k = (t - WINDUP_MS) / SPINUP_MS                       # 0 -> 1
                self.servo.pulse_us(self.neutral + full * k)
                return
            else:
                self.started_at = None                                # at full speed
        if self.spinning:
            self.servo.pulse_us(self.spin_us)                         # every loop, so speed changes apply at once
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
        if self.spinning:
            return False
        self.spinning = True
        # random start offset so the reels don't step in lockstep
        self.last_step = time.ticks_add(time.ticks_ms(), -random.randint(0, STEP_MS))
        return True

    def stop(self):
        if not self.spinning:
            return False
        self.spinning = False         # stays on the symbol it is showing
        return True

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




# ================================================================= PACHISLO (stand-alone game)
# Modelled on a Japanese skill-stop machine: bet, pull the lever, stop each reel yourself.
# Like the real thing, the result is drawn the moment the lever is pulled, and the reels
# (positional servos) "slip" onto it when you press STOP. 360 servos can't show a symbol,
# so there the lights tell you the result. Credits are play tokens only: no money.
MODE = "auto"              # "auto" = pachislo whenever the app has been quiet APP_TIMEOUT_MS
APP_TIMEOUT_MS = 8_000     # the app sends "hb" every 3 s while it is connected
MAX_BET = 3
CREDIT_MAX = 50            # like a real credit meter; anything over goes to the "hopper"
FREE_TOKENS = True         # BET with an empty meter drops in a free play token
HOLD_TO_SPIN_MS = 700      # hold BET this long = pull the lever (no lever wired needed)
MIN_SPIN_MS = 400          # STOP buttons wait this long after the lever (reels get up to speed)
AUTO_STOP_MS = 30_000      # reels still spinning this long stop one by one by themselves (0 = never)
RESET_HOLD_MS = 3_000      # hold RESET this long = next odds level
ODDS_LEVEL = 3             # 1-6, like the machine's odds-changing button
# Chance per spin, out of 1000, for (big bonus, regular bonus, small win) at each odds level.
# Much kinder than a real machine so a living-room novelty actually pays off now and then.
ODDS = {1: (12, 20, 140), 2: (15, 25, 160), 3: (20, 30, 180),
        4: (25, 35, 200), 5: (30, 45, 220), 6: (40, 60, 250)}
PAY_WIN = 2                # small win pays bet x this
PAY_REG, PAY_BIG = 15, 30  # credits for landing a bonus ...
REG_GAMES, BIG_GAMES = 4, 8  # ... then this many free bonus games
PAY_BONUS_GAME = 8         # every bonus game is a win worth this
REACH_CHANCE = 3           # 1 in N losses fake a "reach" too, to keep the tension honest-ish
RESULT_MS = {"win": 3_000, "reg": 6_000, "big": 10_000, "loss": 1_200, "bonus": 2_000}
# Positional servos: which symbol each result lands on (index into SYMBOL_ANGLES).
SYMBOLS = ("7", "BAR", "BELL", "CHERRY", "REPLAY", "PLUM")
LAND_ON = {"big": 0, "reg": 1, "win": 2, "bonus": 2}


class Pachislo:
    def __init__(self, reels, payout):
        self.reels, self.payout = reels, payout
        self.credits = self.bet = self.games = self.bonus_left = 0
        self.odds = ODDS_LEVEL
        self.state = "attract"     # attract, ready, spin, result
        self.outcome = None
        self.spin_at = self.result_at = 0
        self.targets = [0, 0, 0]
        self.reach = False

    def report(self):
        print("GAME %s %d %d %d %d %d %s" % (self.state, self.credits, self.bet, self.games,
                                             self.bonus_left, self.odds, MODE))

    def _wait(self):
        """Back to waiting for a bet (or attract when the meter is empty)."""
        self.state = "ready" if (self.credits or self.bet or self.bonus_left) else "attract"
        lights_event("bonus" if self.bonus_left else ("bet" if self.bet else
                     ("idle" if self.credits else "attract")))
        self.report()

    def add_bet(self, n=1):
        if self.state == "spin" or self.bonus_left:
            return
        added = 0
        while self.bet < MAX_BET and added < n:
            if self.credits:
                self.credits -= 1
            elif not FREE_TOKENS:
                break
            self.bet += 1
            added += 1
        if added:
            print("BET", self.bet)
            self.state = "ready"
            _show.enter(S_BET, time.ticks_ms())       # restart the token-drop flash
            self.report()
        elif n == 1 and self.bet == MAX_BET:
            self.lever()                              # BET again at 3 = pull the lever

    def lever(self):
        if self.state == "spin":
            return
        if not self.bet and not self.bonus_left:
            print("Bet first (BET or MAX BET).")
            return
        big, reg, win = ODDS[self.odds]
        r = rnd(1000)
        if self.bonus_left:
            self.outcome = "bonus"
        elif r < big:
            self.outcome = "big"
        elif r < big + reg:
            self.outcome = "reg"
        elif r < big + reg + win:
            self.outcome = "win"
        else:
            self.outcome = "loss"
        sym = LAND_ON.get(self.outcome)
        if sym is None:                               # a loss: any line except three the same
            self.targets = [rnd(len(SYMBOL_ANGLES)) for _ in range(3)]
            if self.targets[0] == self.targets[1] == self.targets[2]:
                self.targets[2] = (self.targets[2] + 1) % len(SYMBOL_ANGLES)
        else:
            self.targets = [sym] * 3
        self.reach = self.outcome in ("big", "reg") or (self.outcome == "loss" and rnd(REACH_CHANCE) == 0)
        self.games += 1
        self.state = "spin"
        self.spin_at = time.ticks_ms()
        for r_ in self.reels:
            r_.start()
        print("LEVER game", self.games)
        lights_event("bonus" if self.bonus_left else "spin")
        self.report()

    def stop(self, i):
        if self.state != "spin" or time.ticks_diff(time.ticks_ms(), self.spin_at) < MIN_SPIN_MS:
            return
        r = self.reels[i]
        if not r.stop():
            return
        if isinstance(r, PositionalReel):            # reel "slips" onto the drawn symbol
            r.symbol = self.targets[i]
            r.servo.angle(SYMBOL_ANGLES[r.symbol])
        _flash_at[0] = time.ticks_ms()
        left = sum(1 for x in self.reels if x.spinning)
        print("STOP reel", i + 1)
        if left == 1 and self.reach:
            lights_event("reach")
        if left == 0:
            self.evaluate()

    def evaluate(self):
        o = self.outcome
        pay = {"win": self.bet * PAY_WIN, "reg": PAY_REG, "big": PAY_BIG, "bonus": PAY_BONUS_GAME}.get(o, 0)
        if o == "bonus":
            self.bonus_left -= 1
        elif o == "reg":
            self.bonus_left = REG_GAMES
        elif o == "big":
            self.bonus_left = BIG_GAMES
        self.bet = 0
        self.add_credits(pay)
        print("RESULT", o.upper(), "+%d" % pay, "(line: %s)" % " ".join(SYMBOLS[t] for t in self.targets)
              if SERVO_MODE == "positional" else "")
        lights_event({"win": "win", "reg": "reg", "big": "big", "bonus": "win", "loss": "loss"}[o])
        self.state = "result"
        self.result_at = time.ticks_ms()
        self.report()

    def add_credits(self, n):
        self.credits += n
        if self.credits > CREDIT_MAX:                 # meter full: the hopper "pays" the rest
            extra = self.credits - CREDIT_MAX
            self.credits = CREDIT_MAX
            print("HOPPER", extra)
            self.hopper()

    def hopper(self):
        if self.payout and self.payout.out:
            self.payout.out.value(1)
            self.payout.out_until = time.ticks_add(time.ticks_ms(), PAYOUT_OUT_MS)

    def cashout(self):
        if self.state == "spin":
            return
        self.credits += self.bet                      # cancel: the bet goes back on the meter
        self.bet = 0
        if self.credits:
            print("CASHOUT", self.credits)
            self.credits = 0
            if self.payout:
                self.payout.fire("cash out")         # wiggle + jackpot lights + motor
        self._wait()

    def reset(self, quiet=False):
        """Door-key reset: stop the reels, clear the meter and bonus, back to attract."""
        for r in self.reels:
            r.stop()
        self.credits = self.bet = self.bonus_left = 0
        self.state = "attract"
        if not quiet:
            print("RESET")
            lights_event("attract")
            self.report()

    def next_odds(self):
        self.odds = self.odds % 6 + 1
        print("ODDS", self.odds)
        lights_event("odds")
        self.report()

    def update(self):
        now = time.ticks_ms()
        if self.state == "spin" and AUTO_STOP_MS and time.ticks_diff(now, self.spin_at) > AUTO_STOP_MS:
            for i, r in enumerate(self.reels):        # one reel per loop pass, left to right
                if r.spinning:
                    self.stop(i)
                    self.spin_at = time.ticks_add(now, -AUTO_STOP_MS + 300)
                    break
        if self.state == "result" and time.ticks_diff(now, self.result_at) > RESULT_MS.get(self.outcome, 2000):
            self._wait()


def load_presets():
    try:
        with open("presets.json") as f:
            d = json.load(f)
        for k, v in d.get("presets", {}).items():
            PRESETS[k] = (v[0], v[1], [tuple(c) for c in v[2]])
        USES.update(d.get("uses", {}))
    except Exception:
        pass


def save_presets():
    with open("presets.json", "w") as f:
        json.dump({"presets": PRESETS, "uses": USES}, f)


def parse_preset(words):
    """[TYPE, SPEED, c1, c2, c3] -> (type, speed, [colours]) or raises ValueError."""
    if len(words) < 3 or words[0] not in PRESET_TYPES:
        raise ValueError("TYPE is one of " + " ".join(PRESET_TYPES))
    cols = []
    for h in (words[2:5] + words[2:3] * 3)[:3]:
        h = h.lstrip("#")
        cols.append((int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
    return (words[0], max(1, min(100, int(words[1]))), cols)


def preset_cmd(args):
    """Returns an error text, or None when it worked."""
    sub = args[0] if args else "list"
    if sub == "list":
        print("PRESETS " + " ".join("%s:%s:%d:%s" % (k, v[0], v[1], ":".join(
            "%02x%02x%02x" % c for c in v[2])) for k, v in PRESETS.items()))
        print("USES " + " ".join("%s=%s" % kv for kv in USES.items()))
        return None
    if sub == "try":
        _try[0] = parse_preset(args[1:])
        lights_event("attract")
        return None
    name = args[1] if len(args) > 1 else ""
    if not name or len(name) > 16:
        return "preset needs a NAME (up to 16 letters)"
    if sub == "save":
        PRESETS[name] = parse_preset(args[2:])
    elif sub == "play":
        if name in ("off", "auto"):
            _try[0] = None
        elif name not in PRESETS:
            return "no preset " + name
        else:
            _try[0] = PRESETS[name]
        lights_event("attract")
        return None
    elif sub == "use":
        target = args[2] if len(args) > 2 else "none"
        if name not in SLOT_FOR.values():
            return "slots are " + " ".join(SLOT_FOR.values())
        if target == "none":
            USES.pop(name, None)
        elif target in PRESETS:
            USES[name] = target
        else:
            return "no preset " + target
    elif sub == "del":
        PRESETS.pop(name, None)
        for k in [k for k, v in USES.items() if v == name]:
            USES.pop(k)
    else:
        return "preset save|try|play|use|del|list"
    save_presets()
    return None


def pins_line():
    return "PINS " + " ".join("%s=%s" % (k, "none" if v is None else v) for k, v in PINS.items())


def pinmap_cmd(args):
    """'pinmap default' or 'pinmap name=gp ...': checks, saves pins.json and restarts. Error text or None."""
    if args == ["default"]:
        new = dict(_PIN_DEFAULTS)
    else:
        new = dict(PINS)
        for a in args:
            k, _, v = a.partition("=")
            if k not in new:
                return "unknown pin name " + k
            if v == "none":
                new[k] = None
                continue
            try:
                v = int(v)
            except ValueError:
                return "%s needs a GP number or none" % k
            if not 0 <= v <= 29 or v in (23, 24, 25):
                return "GP%d can't be used (0-29, not 23-25)" % v
            new[k] = v
    for k in ("led", "servo1", "servo2", "servo3"):
        if new[k] is None:
            return k + " must have a pin"
    used = [v for v in new.values() if v is not None]
    if len(used) != len(set(used)):
        return "two things share one pin"
    with open(PINS_FILE, "w") as f:
        json.dump(new, f)
    PINS.update(new)
    print(pins_line())
    print("Pin map saved. Restarting...")
    return None


# ---------------------------------------------------------------- one-Pico glue
SHOWS = {"rainbow": p_rainbow, "marquee": p_marquee, "comet": p_comet,
         "twinkle": p_twinkle, "breathe": p_breathe, "attract": p_attract, "chase": p_spinchase,
         "strobe": p_winstrobe, "jackpot": p_bonusjackpot, "reels": p_spin, "bonus": p_bonusgame}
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
    if _ruler_until[0] is not None:                 # ruler showing: leave the strip alone
        if time.ticks_diff(now, _ruler_until[0]) < 0:
            return
        ruler_off()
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


def speed_offset(pct):
    """Speed percent (1-100) -> pulse offset from neutral for 360 servos, on a curve (see SPEED_PCT)."""
    k = max(1, min(100, pct)) / 100
    full = abs(SPIN_OFFSET_US)
    off = SLOWEST_US + (full - SLOWEST_US) * k * k
    return int(off if SPIN_OFFSET_US >= 0 else -off)


def set_speed(pct, reels):
    global SPEED_PCT, STEP_MS
    SPEED_PCT = max(1, min(100, pct))
    for r in reels:
        if isinstance(r, ContinuousReel):
            r.set_speed(speed_offset(SPEED_PCT))
    # positional servos: 100% = 40 ms per symbol, 1% = 300 ms
    STEP_MS = int(300 - 260 * (SPEED_PCT - 1) / 99)


def report(reels):
    print("REELS %d %d %d SPEED %d" % (tuple(1 if r.spinning else 0 for r in reels) + (SPEED_PCT,)))


def command(word, reels, start, stop, payout):
    parts = word.split()
    if not parts:
        return
    cmd = parts[0]
    arg = parts[1] if len(parts) > 1 else None
    ok = True
    global MODE
    game = _game if _mode_now[0] == "pachislo" else None
    err = None
    if cmd == "hb":                  # app heartbeat: only keeps app mode alive
        return
    if game and cmd in ("spin", "start", "spinall", "startall", "lever"):
        game.lever()
    elif game and cmd in ("stop", "stopall"):
        for i in range(3):
            game.stop(i)
    elif game and len(cmd) > 1 and cmd[-1] in "123" and cmd[:-1] in ("stop", "spin", "start"):
        game.stop(int(cmd[-1]) - 1) if cmd[:-1] == "stop" else game.lever()
    elif cmd in ("spin", "start", "spinall", "startall", "lever"):
        start(None)
    elif cmd in ("stop", "stopall"):
        stop(None)
    elif len(cmd) > 1 and cmd[-1] in "123" and cmd[:-1] in ("spin", "start", "stop"):
        n = int(cmd[-1]) - 1
        start(n) if cmd[:-1] != "stop" else stop(n)
    elif cmd in ("bet", "maxbet", "cashout", "odds", "game", "reset", "mode") and not (
            cmd in ("bet", "maxbet", "cashout") and not game):
        if cmd == "bet":
            game.add_bet(1)
        elif cmd == "maxbet":
            game.add_bet(MAX_BET)
        elif cmd == "cashout":
            game.cashout()
        elif cmd == "reset":
            lights_event("reset")
            _game.reset()
        elif cmd == "odds" and arg:
            try:
                _game.odds = max(1, min(6, int(arg)))
            except ValueError:
                err = "odds takes 1-6"
            if not err:
                lights_event("odds")
        elif cmd == "mode" and arg:
            if arg in ("auto", "app", "pachislo"):
                MODE = arg
            else:
                err = "mode is auto, app or pachislo"
        _game.report()
    elif cmd in ("bet", "maxbet", "cashout"):
        err = "%s works in pachislo mode (\"mode pachislo\")" % cmd
    elif cmd == "pins":
        print(pins_line())
    elif cmd == "pinmap":
        err = pinmap_cmd(parts[1:])
        if not err:
            print("ok", word)
            time.sleep_ms(200)
            machine.soft_reset()
    elif cmd == "preset":
        try:
            err = preset_cmd(parts[1:])
        except (ValueError, IndexError) as e:
            err = "bad preset: %s" % e
    elif cmd == "payout":
        if payout:
            payout.fire("command")
        else:
            print("error payout is turned off (PAYOUT_ENABLED)")
            ok = False
    elif cmd in ("ping", "hello"):
        print("HELLO picoslot %d %s %d" % (VERSION, SERVO_MODE, NUM_LEDS))
    elif cmd == "status":
        pass                         # REELS line below
    elif cmd == "show" and arg:
        _try[0] = PRESETS.get(arg)
        if arg == "auto":
            ATTRACT_PLAYLIST[:] = DEFAULT_PLAYLIST
        elif arg in SHOWS:
            ATTRACT_PLAYLIST[:] = [SHOWS[arg]]
        elif not _try[0]:
            print("error shows are:", " ".join(SHOWS), "auto", " ".join(PRESETS))
            return
        _show.attract_idx = 0
        lights_event("attract")
    elif cmd == "speed" and arg:
        try:
            v = int(float(arg))
        except ValueError:
            print("error speed takes a percent, e.g. speed 60")
            return
        if v > 100:                  # old style: a pulse offset in us (e.g. "speed 450")
            v = int(100 * max(0, (v - SLOWEST_US) / max(1, abs(SPIN_OFFSET_US) - SLOWEST_US)) ** 0.5)
        set_speed(v, reels)
    elif cmd == "leds" and arg:
        try:
            n = int(arg)
        except ValueError:
            print("error leds takes a number, e.g. leds 230")
            return
        ruler_off()
        set_leds(n)
        print("LEDS %d" % NUM_LEDS)
    elif cmd == "ruler":
        if arg == "off":
            ruler_off()
        else:
            ruler_on()
    elif cmd == "brightness" and arg:
        global BRIGHTNESS
        try:
            BRIGHTNESS = max(0.0, min(1.0, float(arg)))
        except ValueError:
            print("error brightness takes a number from 0 to 1")
            return
    elif cmd in LIGHT_WORDS:
        lights_event(word)
    else:
        print("error unknown command:", word)
        return
    if err:
        print("error", err)
        return
    if ok:
        print("ok", word)
    if cmd in ("speed", "status", "ping", "hello"):
        report(reels)               # reel starts and stops are reported by the main loop


LIGHT_WORDS = ("coin", "credit", "win", "bigwin", "jackpot", "attract", "next", "idle",
               "reach", "reg", "big", "bonus", "loss", "door", "door_end", "tilt", "tilt_end", "reset")


_mode_now = ["app"]                # which mode the buttons are in right now
_app_seen = [0]                    # last time a command arrived over USB


def main():
    global _show, _game
    if COUNT_TEST:
        count_test()
    load_presets()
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
    start_btn = Button(START_PIN)                  # BET in pachislo mode
    stop_btns = [Button(p) for p in STOP_PINS]
    payout = Payout(reels) if PAYOUT_ENABLED else None
    payout_btn = Button(PAYOUT_BUTTON_PIN)         # CASH OUT in pachislo mode
    lever_btn = Button(PINS["lever"])
    maxbet_btn = Button(PINS["maxbet"])
    reset_btn = Button(PINS["reset"])
    _game = Pachislo(reels, payout)
    state = {"round": False}
    usb_pending, uart_pending = [""], [""]
    _app_seen[0] = time.ticks_add(time.ticks_ms(), -APP_TIMEOUT_MS - 1)

    def start(i=None):
        """i = reel index 0-2, or None for every reel that is stopped."""
        started = [n for n in (range(3) if i is None else (i,)) if reels[n].start()]
        if not started:
            return
        print("SPIN reel", " ".join(str(n + 1) for n in started))
        if not state["round"]:
            lights_event("spin")
        state["round"] = True

    def stop(i=None):
        """i = reel index 0-2, or None for all spinning reels."""
        stopped = [n for n in (range(3) if i is None else (i,)) if reels[n].stop()]
        if not stopped:
            return
        print("STOP reel", " ".join(str(n + 1) for n in stopped))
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

    def switch_mode(now):
        want = "pachislo" if MODE == "pachislo" or (
            MODE == "auto" and time.ticks_diff(now, _app_seen[0]) > APP_TIMEOUT_MS) else "app"
        if want == _mode_now[0]:
            return
        _mode_now[0] = want
        for r in reels:                            # a half-played round never carries over
            r.stop()
        state["round"] = False
        if _game.state == "spin":
            _game.credits += _game.bet             # refund the bet
            _game.bet = 0
        print("MODE", want)
        if want == "pachislo":
            _game._wait()
        else:
            _game.state = "ready" if _game.credits else "attract"
            lights_event("idle")
            _game.report()

    print("HELLO picoslot %d %s %d" % (VERSION, SERVO_MODE, NUM_LEDS))
    print("Slot machine ready. No app: pachislo game (BET, LEVER, STOP 1-3). App: START spins all.")
    print("Commands: spin stop spin1-3 stop1-3 speed payout status | mode auto/app/pachislo | bet maxbet lever "
          "cashout reset odds game | show <name> | preset ... | pins pinmap | brightness leds ruler")
    print(pins_line())

    try:
        while True:
            now = time.ticks_ms()
            before = [r.spinning for r in reels]
            switch_mode(now)
            pach = _mode_now[0] == "pachislo"
            bet_p = start_btn.pressed()
            lever_p, max_p, cash_p, reset_p = (lever_btn.pressed(), maxbet_btn.pressed(),
                                               payout_btn.pressed(), reset_btn.pressed())
            stops = [b.pressed() for b in stop_btns]
            if pach:
                if bet_p:
                    _game.add_bet(1)
                if start_btn.held(HOLD_TO_SPIN_MS) or lever_p:
                    _game.lever()
                if max_p:
                    _game.add_bet(MAX_BET)
                for i, p in enumerate(stops):
                    if p:
                        _game.stop(i)
                if cash_p:
                    _game.cashout()
                if reset_p:
                    lights_event("reset")
                    _game.reset()
                if reset_btn.held(RESET_HOLD_MS):
                    _game.next_odds()
            else:
                if bet_p or lever_p:
                    start(None)
                for i, p in enumerate(stops):
                    if p:
                        stop(i)
                if reset_p:
                    stop(None)
                if cash_p and payout:
                    payout.fire("button")
            for inp in inputs:
                inp.poll(now, lights_event)
            for line in read_lines(usb_read, usb_pending):
                _app_seen[0] = time.ticks_ms()
                switch_mode(_app_seen[0])
                command(line.strip().lower(), reels, start, stop, payout)
            for line in read_lines(uart_read, uart_pending):
                lights_event(line)
            for r in reels:
                r.update()
            if [r.spinning for r in reels] != before:
                report(reels)       # tells the app about cabinet buttons too
            if payout:
                payout.update()
            if pach:
                _game.update()
            # App mode round over: check for a line-up, otherwise calm the lights down.
            elif state["round"] and not any(r.spinning for r in reels):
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
