# main.py  -  ONE-PICO SLOT MACHINE: 3 servo reels + LED light show (MicroPython)
#
# Power-up goes straight into STANDALONE (the pachislo skill-stop game) with the settings saved in
# config.json. Nothing waits for USB: the phone app is an occasional service / calibration console.
#
#   STANDALONE: BET inserts play tokens and bets 1-3, MAX BET bets 3, only the LEVER (spin button) spins
#     (and only with a bet on), STOP 1/2/3 stop each reel (or they stop by themselves in AUTO stop mode), then the lights show
#     WIN / REGULAR BONUS / BIG BONUS / LOSS. CASH OUT empties the credit meter.
#     Credits are pretend play tokens: no money, nothing to buy, just a decorative novelty.
#   DIAG: the app drives the reels directly (SPIN / STOP / JOG), cabinet button presses are reported
#     as EVT:BTN:<id>:<1|0> lines, and the cabinet falls back to STANDALONE after 8 s of serial silence.
#
# Service protocol (115200 baud, one command per line, answered with OK:<msg> or ERR:<reason>):
#   PING                       -> PONG:FW=<ver>
#   GET:STATE                  -> STATE:MODE=<STANDALONE|DIAG>,LEDS=<n>,BRI=<0-255>,PRESET=<id>,PINS=<13 GPs>,
#                                 TRIMS=<9 us>,UPTIME=<s>,DIRTY=<0|1>,SERVO=<CONT|POS>,SND=<0|1>,VOL=<0-10>,
#                                 AUDIO=<OK|OFF|NOPIN|NOFILES>,PWM=<8|9|10>,ATR=<0|1>,STOP=<SKILL|AUTO>,SPINMS=<ms>
#   MODE:<STANDALONE|DIAG>     SPIN:<ALL|1|2|3>     STOP:<ALL|1|2|3>     JOG:<1|2|3>:<delta_us>
#   LED:PRESET:<id>            LED:BRI:<0-255>      LED:TEST:<RED|GREEN|BLUE|WALK|OFF>
#   CFG:LEDS:<1-300>           CFG:TRIM:<1|2|3>:<min_us>,<max_us>,<stop_us>
#   CFG:PINS:S1=<g>,S2=<g>,S3=<g>,LED=<g>,B1=<g>,B2=<g>,B3=<g>,BS=<g>   (also BET MAXBET CASH RST MOTOR AUD VOLUP VOLDN KNOB)
#   CFG:SAVE                   CFG:RESET            SYS:BOOTSEL
#   CFG:STOPMODE:<SKILL|AUTO>  SKILL = STOP 1/2/3 stop the reels (pachislo). AUTO = like a regular slot machine:
#                              LEVER / MAX BET spins all 3, they stop by themselves in a random order, at random times.
#   CFG:SPINTIME:<1000-10000>  AUTO mode: about how long (ms) the reels spin before the first one stops
#   SND:ON   SND:OFF   SND:VOL:<0-10>   SND:TEST:<clip name, e.g. jackpot_siren>   SND:STOP
#   SND:PWM:<8|9|10>           sound carrier 488 / 244 / 122 kHz
#   SND:ATTRACT:<ON|OFF>       the idle attract jingle (every 2 minutes)
#   SND:DIAG                   PWM / DMA register snapshot for troubleshooting
#   Sound editor (2.2.0): every game moment ("event", named after its built-in clip) plays the clip that
#   sounds.json maps it to, or its built-in clip when it has no entry. "" = that moment stays silent.
#   SND:CLIPS                  -> OK:CLIPS:FREE=<bytes>:<clip>=<bytes>,...   (every .wav in sfx/)
#   SND:MAPS                   -> OK:MAPS:<event>=<clip or ->,...   (only the changed events)
#   SND:MAP:<event>:<clip|->   set one event (- = silent, the event's own name = back to built-in), saved at once
#   SND:RESETMAP               every event back to its built-in clip
#   SND:DEL:<clip>             delete a custom clip (c_ names only); events that used it go back to built-in
#   Custom clips (sfx/c_<name>.wav) are written by the app over the raw REPL; Install controller keeps them.
# PINS in STATE are in the order S1 S2 S3 LED B1 B2 B3 BS BET MAXBET CASH RST MOTOR AUD VOLUP VOLDN KNOB (-1 = not used);
# TRIMS are min,max,stop for reel 1, then 2, then 3. Protocol changes are live at once, but only
# CFG:SAVE (or CFG:RESET) writes flash.
#
# The older lowercase words (spin, stop1, speed 60, show rainbow, preset ..., bet, mode auto ...) still
# work for Thonny and older app versions; see combined/README.md.
#
# This file is too big (~90 KB) for MicroPython to compile on the Pico itself (MemoryError). The app's build
# precompiles it with mpy-cross to slot.mpy, and Install controller writes slot.mpy plus a small main.py that
# does "import slot". By hand: mpy-cross -s slot.py -o slot.mpy main.py, copy slot.mpy, main.py = "import slot".

from machine import Pin, PWM
import random
import time
import math
import sys
import os
import machine
import neopixel
import json
import builtins

PRINT_WINDOW_MS = 10_000   # print only while a USB host has sent a line in the last 10 s


def print(*args, **kw):
    """Only prints while the app (or Thonny) is talking to the Pico. A USB print waits up to 500 ms when a host
    holds the port open but isn't reading (phone app closed with the cable still in). That froze the main loop,
    so the sound DMA replayed its 128 ms buffer 3-4 times ("dit dit dit") and the reels/LEDs hiccuped."""
    seen = globals().get("_app_seen")
    if seen is None or time.ticks_diff(time.ticks_ms(), seen[0]) < PRINT_WINDOW_MS:
        builtins.print(*args, **kw)

try:
    import rp2
    import array
except ImportError:
    rp2 = None

try:
    import sound                 # cabinet sound effects (sound.py + the sfx/ folder on the Pico)
except Exception as e:
    print("SOUND: off (%s)" % e)
    sound = None

try:
    import select
    _poll = select.poll()
    _poll.register(sys.stdin, select.POLLIN)
except Exception:
    _poll = None

FW_VERSION = "2.4.1"
VERSION = 5              # older apps check this with "ping" -> "HELLO picoslot 5"

# "continuous" = 360 degree MG90S (spins forever, no position control)
# "positional" = normal 180 degree MG90S (moves to an angle and holds it)
SERVO_MODE = "continuous"
REEL_DIRECTION = 1       # -1 spins the 360 reels the other way (towards each trim's min pulse)

# ================================================================ PIN MAP
# Protocol key -> internal name. Buttons/switches go from the pin to G (GND) with the internal
# pull-up, so a pin with nothing wired just reads "not pressed". None = not used.
# The three servos must sit on different RP2040 PWM slices (slice = (GP >> 1) & 7), so pairs like
# GP0+GP1 are refused. The app's Calibration tab changes these; CFG:SAVE keeps them in config.json.
PIN_ROLES = (("S1", "servo1"), ("S2", "servo2"), ("S3", "servo3"), ("LED", "led"),
             ("B1", "stop1"), ("B2", "stop2"), ("B3", "stop3"), ("BS", "lever"),
             ("BET", "bet"), ("MAXBET", "maxbet"), ("CASH", "cashout"), ("RST", "reset"), ("MOTOR", "motor"),
             ("AUD", "audio"), ("VOLUP", "volup"), ("VOLDN", "voldn"), ("KNOB", "knob"))
DEFAULT_PINS = {
    "servo1":   0,   # reel 1 MG90S signal (orange)       PWM slice 0
    "servo2":   2,   # reel 2                             PWM slice 1
    "servo3":   4,   # reel 3                             PWM slice 2
    "led":     15,   # LED strip DIN (through a 330 ohm resistor / level shifter)
    "stop1":    7,   # skill-stop buttons
    "stop2":    8,
    "stop3":    9,
    "lever":    3,   # spin lever / spin button
    "bet":      6,   # insert play token / BET 1-3 (hold = pull lever)
    "maxbet":   1,   # MAX BET button
    "cashout": 10,   # cash-out / cancel bet
    "reset":    5,   # door-key reset switch (hold 3 s = change odds level)
    "motor":   11,   # output: novelty hopper motor through a MOSFET/relay
    "audio":   14,   # PWM sound out -> amp L input (direct, or via 4.7k with 1k + 10nF to GND). PWM slice 7.
    "volup":   12,   # VOLUME + button (to GND)
    "voldn":   13,   # VOLUME - button (to GND)
    "knob":  None,   # optional volume knob: pot wiper on GP26, GP27 or GP28 (pot ends to 3V3 and GND)
}
KNOB_PINS = (26, 27, 28)    # the ADC pins
NEW_PINS = ("audio", "volup", "voldn", "knob")   # added after the first pin maps were saved
RESERVED_PINS = (23, 24, 25)
REQUIRED_PINS = ("servo1", "servo2", "servo3", "led")
KEY_FOR = dict((n, k) for k, n in PIN_ROLES)
NAME_FOR = dict(PIN_ROLES)


def pwm_slice(gp):
    return (gp >> 1) & 7


def pin_error(p):
    """None when the pin map is usable, else an ERR reason."""
    for n in REQUIRED_PINS:
        if p.get(n) is None:
            return "MISSING_PIN:" + KEY_FOR[n]
    seen = {}
    for n, v in p.items():
        if v is None:
            continue
        if not isinstance(v, int) or not 0 <= v <= 29:
            return "BAD_PIN:" + KEY_FOR.get(n, n)
        if v in RESERVED_PINS:
            return "RESERVED_PIN:GP%d" % v
        if v in seen:
            return "DUPLICATE_PIN:GP%d" % v
        seen[v] = n
    if p.get("knob") is not None and p["knob"] not in KNOB_PINS:
        return "KNOB_NOT_ADC:GP%d" % p["knob"]
    slices = {}
    for n in ("servo1", "servo2", "servo3", "audio"):
        if p.get(n) is None:
            continue
        s = pwm_slice(p[n])
        if s in slices:
            return "PWM_SLICE_SHARED:%s,%s" % (KEY_FOR[slices[s]], KEY_FOR[n])
        slices[s] = n
    return None


# ================================================================ SAVED CONFIG (config.json)
CONFIG_FILE = "config.json"
CONFIG_MAGIC = "PSLT"
CONFIG_VERSION = 1
MAX_LEDS = 300
DEFAULT_LEDS = 200
DEFAULT_BRI = 100          # LED brightness cap 0-255 (100 = ~40%), keeps a full-white frame inside the PSU budget
CONTINUOUS_SPAN_US = 450   # 360 servos: full-speed pulse distance from the stop pulse
DEFAULT_VOLUME = 2         # cabinet sound 0-10. Low on purpose: GP14 may go straight into the amp's line input
DEFAULT_SPIN_MS = 3_000    # AUTO stop mode: base spin time before the first reel stops
DEFAULT_PWM_BITS = 10      # sound carrier: 10 = 122 kHz (default, clearest on the cabinet with the RC filter), 9 = 244, 8 = 488 kHz


def default_trims():
    """[min, max, stop] pulse in us per reel. 360 servos: stop = standing still, max = full speed
    (min with REEL_DIRECTION -1). 180 servos: min/max = 0/180 degrees."""
    if SERVO_MODE == "continuous":
        return [[1500 - CONTINUOUS_SPAN_US, 1500 + CONTINUOUS_SPAN_US, 1500] for _ in range(3)]
    return [[500, 2500, 1500] for _ in range(3)]


def default_config():
    return {"led_count": DEFAULT_LEDS, "max_brightness": DEFAULT_BRI, "preset_id": "auto",
            "servo_trims": default_trims(), "pin_map": dict(DEFAULT_PINS),
            "sound_on": True, "volume": DEFAULT_VOLUME, "pwm_bits": DEFAULT_PWM_BITS, "attract_sound": True,
            "stop_mode": "skill", "spin_ms": DEFAULT_SPIN_MS}


def trim_error(t):
    if (not isinstance(t, list) or len(t) != 3 or not all(isinstance(v, int) for v in t)
            or not 400 <= t[0] <= t[2] <= t[1] <= 2600 or t[0] == t[1]):
        return "BAD_TRIM"
    return None


def _checksum(s):
    n = 0
    for b in s.encode():
        n = (n * 31 + b) & 0xFFFFFFFF
    return n


def _legacy_config():
    """Settings from the older leds.txt / pins.json files, used once when there is no config.json yet."""
    old = {}
    try:
        with open("leds.txt") as f:
            old["led_count"] = int(f.read().strip())
    except Exception:
        pass
    try:
        with open("pins.json") as f:
            old["pin_map"] = json.load(f)
    except Exception:
        pass
    return old


def load_config():
    """Saved config, or defaults when the file is missing or its magic / version / checksum is wrong."""
    cfg = default_config()
    try:
        with open(CONFIG_FILE) as f:
            d = json.load(f)
        body = d["body"]
        if d.get("magic") != CONFIG_MAGIC or d.get("version") != CONFIG_VERSION or d.get("sum") != _checksum(body):
            raise ValueError("checksum")
        saved = json.loads(body)
    except OSError:
        saved = _legacy_config()
    except Exception:
        print("CONFIG: saved settings unreadable, using defaults")
        saved = {}
    n = saved.get("led_count")
    if isinstance(n, int) and 1 <= n <= MAX_LEDS:
        cfg["led_count"] = n
    b = saved.get("max_brightness")
    if isinstance(b, int) and 0 <= b <= 255:
        cfg["max_brightness"] = b
    if isinstance(saved.get("sound_on"), bool):
        cfg["sound_on"] = saved["sound_on"]
    v = saved.get("volume")
    if isinstance(v, int) and 0 <= v <= 10:
        cfg["volume"] = min(v, DEFAULT_VOLUME) if "pwm_bits" not in saved else v   # 2.1.0 saves start quiet
    b = saved.get("pwm_bits")
    if b in (8, 9, 10):
        cfg["pwm_bits"] = b
    if isinstance(saved.get("attract_sound"), bool):
        cfg["attract_sound"] = saved["attract_sound"]
    if isinstance(saved.get("preset_id"), str):
        cfg["preset_id"] = saved["preset_id"]
    if saved.get("stop_mode") in ("skill", "auto"):
        cfg["stop_mode"] = saved["stop_mode"]
    v = saved.get("spin_ms")
    if isinstance(v, int) and 1_000 <= v <= 10_000:
        cfg["spin_ms"] = v
    t = saved.get("servo_trims")
    if isinstance(t, list) and len(t) == 3 and not any(trim_error(x) for x in t):
        cfg["servo_trims"] = t
    p = saved.get("pin_map")
    if isinstance(p, dict):
        merged = dict(DEFAULT_PINS)
        merged.update(dict((k, v) for k, v in p.items() if k in DEFAULT_PINS))
        for n in NEW_PINS:
            if n not in p and merged[n] is not None and merged[n] in p.values():
                merged[n] = None           # map saved before this pin existed already uses that GP
        err = pin_error(merged)
        if err:
            print("CONFIG: saved pin map refused (%s), using the default pins" % err)
        else:
            cfg["pin_map"] = merged
    return cfg


def save_config():
    """The only place that writes settings to flash (CFG:SAVE / CFG:RESET)."""
    body = json.dumps(CFG)
    with open(CONFIG_FILE + ".tmp", "w") as f:
        json.dump({"magic": CONFIG_MAGIC, "version": CONFIG_VERSION, "sum": _checksum(body), "body": body}, f)
    os.rename(CONFIG_FILE + ".tmp", CONFIG_FILE)
    _dirty[0] = False


CFG = load_config()
_dirty = [False]           # live settings differ from what is saved in flash
PINS = CFG["pin_map"]      # live pin map (internal names)
SERVO_PINS = (PINS["servo1"], PINS["servo2"], PINS["servo3"])

# ---------------------------------------------------------------- CONFIG
NUM_LEDS = CFG["led_count"]
BRI = CFG["max_brightness"]
COUNT_MAX = MAX_LEDS     # the LED ruler drives this many LEDs so it can't come up short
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
    # Optional extra signals (button or optocoupler to G, active LOW). Free pins: GP12, GP13, GP16-GP22
    # (GP14 is the sound pin).
    # 13: ("coin", "edge"),     # coin switch
    # 12: ("door", "level"),    # cabinet door switch
}
DEBOUNCE_MS = 30
SPIN_DEBOUNCE_MS = 80      # LEVER, MAX BET and BET must read pressed (and released) this long: a stray
                           # spike on a long button wire (servo / amp noise) can't bet or start the reels by itself
CHATTER_PRESSES = 5        # a game button that "presses" this many times within CHATTER_WINDOW_MS is flickering:
CHATTER_WINDOW_MS = 2_000  # it is ignored for CHATTER_LOCK_MS and the console says which pin (check its wiring)
CHATTER_LOCK_MS = 10_000

# Optional UART from the Arduino Uno helper (Uno TX -> divider -> GP21).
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

# ---------------------------------------------------------------- LED strip driver
if rp2:
    @rp2.asm_pio(sideset_init=rp2.PIO.OUT_LOW, out_shiftdir=rp2.PIO.SHIFT_LEFT, autopull=True, pull_thresh=24)
    def _ws2812():
        wrap_target()
        label("bitloop")
        out(x, 1).side(0)[2]
        jmp(not_x, "do_zero").side(1)[1]
        jmp("bitloop").side(1)[4]
        label("do_zero")
        nop().side(0)[4]
        wrap()

PIO0_TXF0 = 0x50200010     # PIO0 state machine 0 TX FIFO (same address on RP2040 and RP2350)
DREQ_PIO0_TX0 = 0


class Strip:
    """WS2812 output. With rp2 PIO + DMA a frame is clocked out in the background while the loop keeps
    polling buttons and serial (the servos run on hardware PWM and never wait on the LEDs). Firmware
    without rp2.DMA feeds the PIO from the CPU; without PIO the stock neopixel driver is used."""

    def __init__(self, pin):
        self.pin = pin
        self.sm = self.dma = self.np = None
        if rp2:
            try:
                self.buf = array.array("I", [0] * MAX_LEDS)
                self.sm = rp2.StateMachine(0, _ws2812, freq=8_000_000, sideset_base=Pin(pin))
                self.sm.active(1)
            except Exception:
                self.sm = None
        if self.sm:
            try:
                self.dma = rp2.DMA()
                self.ctrl = self.dma.pack_ctrl(size=2, inc_write=False, treq_sel=DREQ_PIO0_TX0)
            except Exception:
                self.dma = None

    def busy(self):
        return self.dma is not None and self.dma.active()

    def write(self, colors, k, count):
        """Sends colors[0:count] scaled by k (0-1). Skips the frame if the last one is still going out."""
        if self.busy():
            return False
        if self.sm is None:
            if self.np is None or self.np.n != count:
                self.np = neopixel.NeoPixel(Pin(self.pin), count)
            for i in range(count):
                c = colors[i]
                self.np[i] = (int(c[0] * k), int(c[1] * k), int(c[2] * k))
            self.np.write()
            return True
        a = self.buf
        for i in range(count):
            c = colors[i]
            a[i] = (int(c[1] * k) << 24) | (int(c[0] * k) << 16) | (int(c[2] * k) << 8)
        if self.dma:
            self.dma.config(read=a, write=PIO0_TXF0, count=count, ctrl=self.ctrl, trigger=True)
        else:
            self.sm.put(memoryview(a)[:count])
        return True

    def wait(self):
        while self.busy():
            time.sleep_us(100)

    def blank(self, count=MAX_LEDS):
        self.wait()
        self.write([(0, 0, 0)] * count, 1, count)

    def close(self):
        self.wait()
        if self.dma:
            self.dma.close()
        if self.sm:
            self.sm.active(0)
        Pin(self.pin, Pin.IN)


strip = None               # made by build_hw()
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
    """Sends the frame with the brightness cap applied."""
    strip.write(buf, BRI / 255, NUM_LEDS)


GOLD = (255, 170, 0)
RED = (255, 0, 0)
WHITE = (255, 255, 255)
GREEN = (0, 255, 40)
BLUE = (0, 60, 255)
PURPLE = (160, 0, 255)

# Simple pseudo-random (no dependency on urandom differences between ports)
_seed = 12345
try:                       # a different sequence every power-up (the RP2040's ring oscillator noise)
    _seed = int.from_bytes(os.urandom(4), "little") & 0x7FFFFFFF
except Exception:
    _seed = time.ticks_us() & 0x7FFFFFFF


def rnd_mix(v):
    """Stir an outside value (like the exact microsecond of a lever pull) into the random sequence."""
    global _seed
    _seed = (_seed ^ (v * 2654435761)) & 0x7FFFFFFF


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



def set_leds(n):
    """Change the LED count live (CFG:SAVE keeps it)."""
    global NUM_LEDS, buf
    n = max(1, min(MAX_LEDS, n))
    strip.blank()                                   # all off, including LEDs past the new end
    NUM_LEDS = n
    ZONES["all"] = (0, n)
    buf = [(0, 0, 0)] * n
    if CFG["led_count"] != n:
        CFG["led_count"] = n
        _dirty[0] = True


def set_bri(v):
    """Brightness cap 0-255 (CFG:SAVE keeps it)."""
    global BRI
    BRI = max(0, min(255, int(v)))
    if CFG["max_brightness"] != BRI:
        CFG["max_brightness"] = BRI
        _dirty[0] = True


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
        strip.blank()
        print("RULER off")


def draw_ruler():
    cols = []
    for i in range(COUNT_MAX):
        n = i + 1
        if n % 100 == 0:
            cols.append((0, 60, 0))
        elif n % 50 == 0:
            cols.append((0, 0, 60))
        elif n % 10 == 0:
            cols.append((60, 0, 0))
        else:
            cols.append((6, 6, 6))
    strip.wait()
    strip.write(cols, 1, COUNT_MAX)



# ================================================================= REELS
# Pulse trims (min / max / stop per reel) are in config.json and tuned from the app's Calibration tab
# (CFG:TRIM, JOG). SERVO_MODE and REEL_DIRECTION are at the top of the file.

# Speed in percent (1-100), changed live by the app's slider or by typing "speed 60".
# Cheap 360 servos only change speed close to the stop pulse and are flat-out by about 200-250 us,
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

# --- just-for-fun payout -------------------------------------------------
# A novelty celebration only: no money. It fires on CASH OUT, the PAYOUT command, or (positional
# mode, DIAG) when all three reels stop on the same symbol. It wiggles the reels, plays the jackpot
# show and can switch on a small motor (candy / token dispenser) on the MOTOR pin.
PAYOUT_ENABLED = True
PAYOUT_ON_LINE_UP = True        # pay out when all reels land on the same symbol (positional mode only)
PAYOUT_OUT_MS = 1500            # how long the motor output stays on
LIGHTS_SIGNAL_PIN = None        # one-Pico build: the lights are told directly, no wire needed
LIGHTS_SIGNAL_MS = 300          # pulled LOW this long to trigger the lights
PAYOUT_WIGGLE = True            # reels do a little happy dance
WIGGLE_STEP_MS = 150

LOOP_MS = 5

# ---------------------------------------------------------------------------


class Button:
    """Button wired from a GPIO to GND, using the Pico's internal pull-up.
    pressed() returns True once per press (debounced). In DIAG mode every debounced change is
    reported as EVT:BTN:<id>:<1 pressed | 0 released>."""

    def __init__(self, pin_no, evt=None, debounce=DEBOUNCE_MS):
        self.pin = Pin(pin_no, Pin.IN, Pin.PULL_UP) if pin_no is not None else None
        self.debounce = debounce
        self.recent = []             # times of the last presses (chatter guard, game buttons only)
        self.locked_until = None
        self.pin_no = pin_no
        self.evt = evt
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
        if raw != self.stable and time.ticks_diff(now, self.changed_at) >= self.debounce:
            self.stable = raw
            self.down_at = now if raw == 0 else None
            self.hold_fired = False
            if raw == 0 and self.debounce > DEBOUNCE_MS and self._chatter(now):
                return False
            if self.evt and _mode_now[0] == "app":
                print("EVT:BTN:%s:%d" % (self.evt, 1 if raw == 0 else 0))
            elif raw == 0 and self.evt:
                print("BTN %s GP%d" % (self.evt, self.pin_no))   # says which input started a game action
            return raw == 0          # 0 = pressed (pulled to GND)
        return False

    def _chatter(self, now):
        """True while this button is locked out for flickering by itself."""
        if self.locked_until is not None:
            if time.ticks_diff(now, self.locked_until) < 0:
                return True
            self.locked_until = None
            print("BTN %s GP%d works again" % (self.evt, self.pin_no))
        self.recent = [t for t in self.recent if time.ticks_diff(now, t) < CHATTER_WINDOW_MS] + [now]
        if len(self.recent) >= CHATTER_PRESSES:
            self.recent = []
            self.locked_until = time.ticks_add(now, CHATTER_LOCK_MS)
            print("BTN %s GP%d is flickering by itself: ignored for %d s. Check its wire and GND." % (
                self.evt, self.pin_no, CHATTER_LOCK_MS // 1000))
            return True
        return False

    def held(self, ms):
        """True once when the button has been held down for ms (call pressed() every loop first)."""
        if self.down_at is None or self.hold_fired or time.ticks_diff(time.ticks_ms(), self.down_at) < ms:
            return False
        self.hold_fired = True
        if self.evt:
            print("BTN %s GP%d held" % (self.evt, self.pin_no))
        return True


class VolumeKnob:
    """Pot on an ADC pin. Reports a new volume 0-10 only when the knob is actually turned (with a
    little hysteresis), so a volume set from the app or the buttons stays until someone moves it."""

    def __init__(self, pin_no):
        self.adc = machine.ADC(Pin(pin_no))
        self.next_at = time.ticks_ms()
        self.pos = None              # last position, in tenths of a volume step

    def poll(self):
        """None, or the volume 0-10 the knob was just turned to (also once at power-up)."""
        now = time.ticks_ms()
        if time.ticks_diff(now, self.next_at) < 0:
            return None
        self.next_at = time.ticks_add(now, 50)
        tenths = self.adc.read_u16() * 100 // 65535
        if self.pos is not None and abs(tenths - self.pos) < 7:
            return None
        self.pos = tenths
        return (tenths + 5) // 10


def change_volume(v, click=True):
    """Volume from the cabinet's buttons or knob: same as the app's SND:VOL."""
    v = max(0, min(10, v))
    if v == CFG["volume"]:
        return
    CFG["volume"] = v
    _dirty[0] = True
    if SND[0]:
        SND[0].set_volume(v)
        if click:
            SND[0].play(clip_for("button_click") or "button_click", P_BIG)     # so the new level can be heard
    if _mode_now[0] == "app":
        print("EVT:VOL:%d" % v)


class Servo:
    def __init__(self, pin_no):
        self.pin_no = pin_no
        self.pwm = PWM(Pin(pin_no))
        self.pwm.freq(50)            # standard servo frame: 20 ms

    def pulse_us(self, us):
        self.pwm.duty_ns(int(us * 1000))

    def off(self):
        self.pwm.duty_ns(0)          # no pulse = servo goes limp

    def release(self):
        self.pwm.deinit()
        Pin(self.pin_no, Pin.IN)


class ContinuousReel:
    """360 degree servo with a slot-machine feel: wind-up, spin-up, spin,
    slow-down, bounce. Speed is a pulse offset from the reel's stop pulse."""

    def __init__(self, index):
        self.index = index
        self.servo = Servo(SERVO_PINS[index])
        self.spinning = False
        self.started_at = None
        self.stopping_since = None
        self.apply_trim()

    def apply_trim(self):
        self.lo, self.hi, self.neutral = CFG["servo_trims"][self.index]
        self.set_speed(SPEED_PCT)
        if not self.busy():
            self.servo.pulse_us(self.neutral)

    def busy(self):
        return self.spinning or self.stopping_since is not None

    def set_speed(self, pct):
        full = (self.hi if REEL_DIRECTION >= 0 else self.lo) - self.neutral
        off = speed_offset(pct, full)
        # the per-reel variation shrinks with the speed so a slow reel never lands in the dead band
        vary = SPEED_VARIATION_US[self.index] * abs(off) // max(1, abs(full))
        self.spin_us = self.neutral + off + vary
        self.sign = 1 if full >= 0 else -1

    def out(self, us):
        self.servo.pulse_us(max(self.lo, min(self.hi, us)))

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
                self.out(self.neutral - self.sign * 120)                # little kick backwards
                return
            if t < WINDUP_MS + SPINUP_MS:
                k = (t - WINDUP_MS) / SPINUP_MS                       # 0 -> 1
                self.out(self.neutral + full * k)
                return
            else:
                self.started_at = None                                # at full speed
        if self.spinning:
            self.out(self.spin_us)                                    # every loop, so speed changes apply at once
            return
        if self.stopping_since is None:
            return
        t = time.ticks_diff(now, self.stopping_since)
        if t < SLOWDOWN_MS:
            k = 1 - t / SLOWDOWN_MS                                   # 1 -> 0
            self.out(self.neutral + full * k * k)                     # eases off fast, then settles
        elif t < SLOWDOWN_MS + BOUNCE_MS:
            self.out(self.neutral - self.sign * 100)                  # bounce back as it lands
        else:
            self.out(self.neutral)
            self.stopping_since = None


class PositionalReel:
    """180 degree servo: steps through symbol angles, stops on one of them."""

    def __init__(self, index):
        self.index = index
        self.servo = Servo(SERVO_PINS[index])
        self.symbol = 0
        self.spinning = False
        self.last_step = time.ticks_ms()
        self.direction = 1
        self.apply_trim()

    def apply_trim(self):
        self.lo, self.hi, self.neutral = CFG["servo_trims"][self.index]
        if not self.spinning:
            self.goto(SYMBOL_ANGLES[self.symbol])

    def busy(self):
        return self.spinning

    def goto(self, deg):
        deg = max(0, min(180, deg))
        self.servo.pulse_us(self.lo + (self.hi - self.lo) * deg / 180)

    def out(self, us):
        self.servo.pulse_us(max(self.lo, min(self.hi, us)))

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
        self.goto(SYMBOL_ANGLES[self.symbol])


class Payout:
    """Just-for-fun payout: wiggle, lights and an optional motor pulse. Nothing in here waits:
    the wiggle runs a step at a time from update(), so buttons and serial keep working."""

    def __init__(self, reels):
        self.reels = reels
        self.out_pin = PINS["motor"]
        self.out = Pin(self.out_pin, Pin.OUT, value=0) if self.out_pin is not None else None
        self.signal = Pin(LIGHTS_SIGNAL_PIN, Pin.OUT, value=1) if LIGHTS_SIGNAL_PIN is not None else None
        self.out_until = None
        self.signal_until = None
        self.wiggle_at = None

    def fire(self, reason):
        print("PAYOUT!", reason)
        sfx("payout_shower", P_BIG)
        now = time.ticks_ms()
        lights_event("payout")
        if self.signal:
            self.signal.value(0)                        # active LOW, like the machine inputs
            self.signal_until = time.ticks_add(now, LIGHTS_SIGNAL_MS)
        if self.out:
            self.out.value(1)
            self.out_until = time.ticks_add(now, PAYOUT_OUT_MS)
        if PAYOUT_WIGGLE:
            self.wiggle_at = now

    def wiggle(self, now):
        # About 1 second. Positional reels nod around their symbol; continuous reels rock back and
        # forth and end at their stop pulse. A reel that is spinning is left alone.
        step = time.ticks_diff(now, self.wiggle_at) // WIGGLE_STEP_MS
        for r in self.reels:
            if r.busy():
                continue
            if isinstance(r, PositionalReel):
                base = SYMBOL_ANGLES[r.symbol]
                r.goto(base if step >= 6 else base + (10 if step % 2 == 0 else -10))
            else:
                r.out(r.neutral if step >= 6 else r.neutral + (120 if step % 2 == 0 else -120))
        if step >= 6:
            self.wiggle_at = None

    def update(self):
        now = time.ticks_ms()
        if self.wiggle_at is not None:
            self.wiggle(now)
        if self.signal_until is not None and time.ticks_diff(now, self.signal_until) >= 0:
            self.signal.value(1)
            self.signal_until = None
        if self.out_until is not None and time.ticks_diff(now, self.out_until) >= 0:
            self.out.value(0)
            self.out_until = None

    def release(self):
        if self.out:
            self.out.value(0)
            Pin(self.out_pin, Pin.IN)


# ================================================================= PACHISLO (stand-alone game)
# Modelled on a Japanese skill-stop machine: bet, pull the lever, stop each reel yourself.
# Like the real thing, the result is drawn the moment the lever is pulled, and the reels
# (positional servos) "slip" onto it when you press STOP. 360 servos can't show a symbol,
# so there the lights tell you the result. Credits are play tokens only: no money.
MODE = "standalone"        # power-up mode; MODE:DIAG hands the reels to the app (see switch_mode)
APP_TIMEOUT_MS = 8_000     # DIAG falls back to STANDALONE after this much serial silence (the app polls every 3 s)
MAX_BET = 3
CREDIT_MAX = 50            # like a real credit meter; anything over goes to the "hopper"
FREE_TOKENS = True         # BET with an empty meter drops in a free play token
# Only the LEVER / spin button starts a spin (and MAX BET in AUTO stop mode), and only with a bet on.
# 2.4.0 removed "hold BET 0.7 s" and "BET again at 3" as spins: a noisy BET wire could start the reels.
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
        self.plan = []             # AUTO stop mode: [(ms after the lever, reel index), ...] still to stop

    def report(self):
        print("GAME %s %d %d %d %d %d %s" % (self.state, self.credits, self.bet, self.games,
                                             self.bonus_left, self.odds, MODE))

    def _wait(self):
        """Back to waiting for a bet (or attract when the meter is empty)."""
        self.state = "ready" if (self.credits or self.bet or self.bonus_left) else "attract"
        if self.state == "attract" and _attract_sfx[0] is None:
            _attract_sfx[0] = time.ticks_add(time.ticks_ms(), -ATTRACT_SOUND_MS + 5_000)   # jingle in 5 s
        lights_event("bonus" if self.bonus_left else ("bet" if self.bet else
                     ("idle" if self.credits else "attract")))
        self.report()

    def add_bet(self, n=1):
        spin_too = n > 1 and CFG["stop_mode"] == "auto"   # AUTO mode: MAX BET bets 3 and spins
        if self.state == "spin" or self.bonus_left:
            if spin_too and self.bonus_left:
                self.lever()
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
            if added > 1 and "coin_rattle" in SOUND_MAP:      # MAX BET with its own sound picked
                sfx("coin_rattle")
            else:                                          # each credit a coin, one step higher (1-2-3)
                ev = "coin_clink2" if self.credits or added > 1 else "coin_drop"
                for k in range(self.bet - added, self.bet):
                    sfx(ev, queue=k > self.bet - added, semis=BET_SEMIS[min(k, 3)])
            print("BET", self.bet)
            self.state = "ready"
            _show.enter(S_BET, time.ticks_ms())       # restart the token-drop flash
            self.report()
        if spin_too and self.bet:
            self.lever()

    def lever(self):
        if self.state == "spin":
            return
        if not self.bet and not self.bonus_left:
            print("Bet first (BET or MAX BET).")
            sfx("error_beep")
            return
        if CFG["stop_mode"] == "auto":
            rnd_mix(time.ticks_us())                  # the moment of the pull changes the whole spin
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
        auto = CFG["stop_mode"] == "auto"
        if auto and self.outcome in ("win", "bonus"):   # AUTO: small wins line up on any small symbol
            sym = 2 + rnd(len(SYMBOLS) - 2)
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
        self.plan = self._stop_plan() if auto else []
        for r_ in self.reels:
            r_.start()
        print("LEVER game", self.games)
        sfx("reel_start", P_REEL)
        sfx("reel_tick", P_TICK, loop=True, queue=True)    # ticks while the reels spin
        lights_event("bonus" if self.bonus_left else "spin")
        self.report()

    def _stop_plan(self):
        """AUTO stop mode: a fresh random stop order and random times for every spin. The first reel stops
        after the set spin time +-35 %, the others 250-1300 ms apart; a "reach" holds the last reel longer."""
        base = CFG["spin_ms"]
        order = [0, 1, 2]
        for k in (2, 1):                              # shuffle
            j = rnd(k + 1)
            order[k], order[j] = order[j], order[k]
        at = base * (65 + rnd(71)) // 100
        plan = []
        for n, i in enumerate(order):
            if n:
                at += 250 + rnd(1051)
                if n == 2 and self.reach:
                    at += 800 + rnd(1700)             # tension before the last reel
            plan.append((max(at, MIN_SPIN_MS), i))
        print("AUTO plan", " ".join("%d@%d" % (i + 1, t) for t, i in plan))
        return plan

    def stop(self, i, auto=False):
        if self.state != "spin" or time.ticks_diff(time.ticks_ms(), self.spin_at) < MIN_SPIN_MS:
            return
        if self.plan and not auto:                    # AUTO mode: the STOP buttons do nothing
            return
        r = self.reels[i]
        if not r.stop():
            return
        if isinstance(r, PositionalReel):            # reel "slips" onto the drawn symbol
            r.symbol = self.targets[i]
            r.goto(SYMBOL_ANGLES[r.symbol])
        _flash_at[0] = time.ticks_ms()
        left = sum(1 for x in self.reels if x.spinning)
        print("STOP reel", i + 1)
        sfx("reel_stop_%d" % (i + 1), P_REEL)
        if left:
            sfx("reel_tick2" if left == 1 and self.reach else "reel_tick", P_TICK, loop=True, queue=True)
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
        t = self.targets
        near = self.reach or t[0] == t[1] or t[1] == t[2]   # two the same on the line
        sfx({"win": "small_win", "reg": "bonus_fanfare", "big": "jackpot_siren", "bonus": "payout_chime",
             "loss": "near_miss" if near else "loss_tone"}[o],
            P_BIG if o in ("reg", "big") else P_RESULT, queue=True)
        if pay > 0:
            sfx_tally(pay, P_BIG if o in ("reg", "big") else P_RESULT)
        self.state = "result"
        self.result_at = time.ticks_ms()
        self.report()

    def add_credits(self, n):
        self.credits += n
        if self.credits > CREDIT_MAX:                 # meter full: the hopper "pays" the rest
            extra = self.credits - CREDIT_MAX
            self.credits = CREDIT_MAX
            print("HOPPER", extra)
            sfx("payout_shower", P_BIG, queue=True)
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
            if not self.payout:
                sfx("payout_shower", P_BIG)         # Payout.fire plays it otherwise
            self.credits = 0
            if self.payout:
                self.payout.fire("cash out")         # wiggle + jackpot lights + motor
        self._wait()

    def reset(self, quiet=False):
        """Door-key reset: stop the reels, clear the meter and bonus, back to attract."""
        for r in self.reels:
            r.stop()
        self.credits = self.bet = self.bonus_left = 0
        self.plan = []
        self.state = "attract"
        if SND[0]:
            SND[0].silence()
        if not quiet:
            print("RESET")
            sfx("button_click")
            lights_event("attract")
            self.report()

    def next_odds(self):
        self.odds = self.odds % 6 + 1
        print("ODDS", self.odds)
        sfx("button_click")
        lights_event("odds")
        self.report()

    def update(self):
        now = time.ticks_ms()
        if self.state == "spin" and self.plan:        # AUTO stop mode: stop each reel when its time comes
            t, i = self.plan[0]
            if time.ticks_diff(now, self.spin_at) >= t:
                self.plan.pop(0)
                self.stop(i, auto=True)
        elif self.state == "spin" and AUTO_STOP_MS and time.ticks_diff(now, self.spin_at) > AUTO_STOP_MS:
            for i, r in enumerate(self.reels):        # one reel per loop pass, left to right
                if r.spinning:
                    self.stop(i)
                    self.spin_at = time.ticks_add(now, -AUTO_STOP_MS + 300)
                    break
        if self.state == "result" and time.ticks_diff(now, self.result_at) > RESULT_MS.get(self.outcome, 2000):
            self._wait()
        if self.state != "attract":
            _attract_sfx[0] = None
        elif ATTRACT_SOUND_MS and CFG["attract_sound"] and _attract_sfx[0] is not None and \
                time.ticks_diff(now, _attract_sfx[0]) >= ATTRACT_SOUND_MS:
            _attract_sfx[0] = now
            sfx("attract_loop", P_TICK)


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
    return "PINS " + " ".join("%s=%s" % (n, "none" if PINS.get(n) is None else PINS[n]) for _, n in PIN_ROLES)


def apply_pins(new):
    """Checks a full pin map and switches every pin over live. Returns an ERR reason or None."""
    err = pin_error(new)
    if err:
        return err
    if any(r.busy() for r in REELS):
        return "REELS_BUSY"
    if new != PINS:
        PINS.clear()
        PINS.update(new)
        _dirty[0] = True
        build_hw()
    return None


def pinmap_cmd(args):
    """Older 'pinmap default' or 'pinmap name=gp ...': checks, applies and saves. Error text or None."""
    if args == ["default"]:
        new = dict(DEFAULT_PINS)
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
                new[k] = int(v)
            except ValueError:
                return "%s needs a GP number or none" % k
    err = apply_pins(new)
    if err:
        return err.lower()
    save_config()
    print(pins_line())
    return None


# ---------------------------------------------------------------- one-Pico glue
SHOWS = {"rainbow": p_rainbow, "marquee": p_marquee, "comet": p_comet,
         "twinkle": p_twinkle, "breathe": p_breathe, "attract": p_attract, "chase": p_spinchase,
         "strobe": p_winstrobe, "jackpot": p_bonusjackpot, "reels": p_spin, "bonus": p_bonusgame}
REEL_FLASH_MS = 150             # white flash when a reel stops
DEFAULT_PLAYLIST = list(ATTRACT_PLAYLIST)
TEST_MS = 60_000                # LED:TEST runs this long unless another show or test is picked
TEST_COLORS = {"RED": (255, 0, 0), "GREEN": (0, 255, 0), "BLUE": (0, 0, 255), "OFF": (0, 0, 0)}

_show = None
_flash_at = [None]
_last_frame = [0]
_test = [None, 0]               # LED:TEST kind and start time


def lights_event(name):
    if _show:
        _show.event(name, time.ticks_ms())


# Sound priorities: a clip only cuts off one of the same or lower priority.
P_TICK, P_BUTTON, P_REEL, P_RESULT, P_BIG = 0, 1, 2, 3, 4
SFX_CLIPS = ("attract_loop", "bonus_fanfare", "button_click", "coin_clink2", "coin_drop", "coin_rattle",
             "error_beep", "jackpot_siren", "loss_tone", "near_miss", "payout_chime", "payout_shower",
             "reel_start", "reel_stop_1", "reel_stop_2", "reel_stop_3", "reel_tick", "reel_tick2",
             "reels_stopped", "small_win")
ATTRACT_SOUND_MS = 120_000      # replay the attract jingle this often while the cabinet sits idle (0 = never)
_attract_sfx = [None]


ERROR_BEEP_GAP_MS = 3000        # error_beep at most this often (a noisy button wire can't make it chatter)
_last_err_beep = [None]


# ---------------------------------------------------------------- sound editor: event -> clip (sounds.json)
SOUNDS_FILE = "sounds.json"
SFX_PATH = "sfx/"
SOUND_MAP = {}      # event -> clip file name (no .wav), "" = silent. Events not in here play their built-in clip.


def clip_ok(name):
    return 0 < len(name) <= 28 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in name)


def clip_exists(name):
    try:
        os.stat(SFX_PATH + name + ".wav")
        return True
    except OSError:
        return False


def load_sound_map():
    SOUND_MAP.clear()
    try:
        with open(SOUNDS_FILE) as f:
            d = json.load(f)
        m = d.get("map", {})
    except (OSError, ValueError, AttributeError):
        return
    for ev, clip in m.items():
        # A clip that is gone (deleted, half-copied) is dropped, so that event falls back to its built-in clip.
        if ev in SFX_CLIPS and isinstance(clip, str) and (clip == "" or (clip_ok(clip) and clip_exists(clip))):
            SOUND_MAP[ev] = clip
        else:
            print("SOUND: %s -> %r ignored, using the built-in clip" % (ev, clip))


def save_sound_map():
    try:
        with open(SOUNDS_FILE + ".tmp", "w") as f:
            json.dump({"v": 1, "map": SOUND_MAP}, f)
        try:
            os.remove(SOUNDS_FILE)
        except OSError:
            pass
        os.rename(SOUNDS_FILE + ".tmp", SOUNDS_FILE)
    except OSError as e:
        print("SOUND: can't save %s (%s)" % (SOUNDS_FILE, e))


def clip_for(event):
    """The clip file an event plays: its sounds.json entry, else the built-in clip. "" = silent."""
    clip = SOUND_MAP.get(event, event)
    if clip and SND[0] and clip in SND[0].missing:
        return event                 # a custom clip that failed to open: play the built-in one instead
    return clip


def sfx(name, prio=P_BUTTON, loop=False, queue=False, semis=0):
    """Plays the clip for game moment `name` (sounds.json or built-in), semis = pitch in semitones."""
    if not SND[0]:
        return
    if name == "error_beep":
        now = time.ticks_ms()
        if _last_err_beep[0] is not None and time.ticks_diff(now, _last_err_beep[0]) < ERROR_BEEP_GAP_MS:
            return
        _last_err_beep[0] = now
    clip = clip_for(name)
    if clip:
        SND[0].play(clip, prio, loop, queue, semis)


BET_SEMIS = (0, 4, 7, 12)      # BET 1, 2, 3 (and beyond): the coin sound climbs a major chord
TALLY_STEP = (0, 4, 7, 12)     # coin tally: 1-2-3-4, then the same a whole tone higher each round
TALLY_MAX = 16                 # most coin notes in one tally (bigger wins just top out)


def sfx_tally(credits, prio=P_RESULT):
    """Coin roll-up after a win: one short coin per credit (up to TALLY_MAX), rising 1-2-3-4 a step
    higher each round, then a ding. Queued after the result sound. Silent if 'coin tally' is mapped to ""."""
    if not SND[0] or credits <= 0 or SOUND_MAP.get("tally_coin") == "":
        return
    coin = clip_for("tally_coin") or "tally_coin"
    n = min(credits, TALLY_MAX)
    top = 0
    for i in range(n):
        top = TALLY_STEP[i % 4] + 2 * (i // 4)
        SND[0].play(coin, prio, False, True, top)
    SND[0].play(clip_for("tally_ding") or "tally_ding", prio, False, True, min(top, 12))


def free_bytes():
    st = os.statvfs("/")
    return st[0] * st[4]


def audio_status():
    if not sound:
        return "NOFILES"
    if PINS.get("audio") is None:
        return "NOPIN"
    return "OK" if SND[0] else "OFF"


def set_show(name):
    """Attract show: a built-in name, "auto" (the playlist) or a saved custom preset. False if unknown."""
    _try[0] = PRESETS.get(name)
    if name == "auto":
        ATTRACT_PLAYLIST[:] = DEFAULT_PLAYLIST
    elif name in SHOWS:
        ATTRACT_PLAYLIST[:] = [SHOWS[name]]
    elif not _try[0]:
        return False
    _test[0] = None
    if CFG["preset_id"] != name:
        CFG["preset_id"] = name
        _dirty[0] = True
    _show.attract_idx = 0
    lights_event("attract")
    return True


def draw_test(now):
    t = time.ticks_diff(now, _test[1])
    if t > TEST_MS:
        _test[0] = None
        return False
    if _test[0] == "WALK":
        fill((0, 0, 0))
        buf[(t // 30) % NUM_LEDS] = WHITE
    else:
        fill(TEST_COLORS[_test[0]])
    return True


def draw_frame(force=False):
    """Draws one LED frame if it's due (FPS). Called from the main loop."""
    now = time.ticks_ms()
    if _ruler_until[0] is not None:                 # ruler showing: leave the strip alone
        if time.ticks_diff(now, _ruler_until[0]) < 0:
            return
        ruler_off()
    if not force and time.ticks_diff(now, _last_frame[0]) < 1000 // FPS:
        return
    _last_frame[0] = now
    if _test[0] and draw_test(now):
        show()
        return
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


def speed_offset(pct, full):
    """Speed percent (1-100) -> pulse offset from the stop pulse for 360 servos, on a curve (see SPEED_PCT).
    full = the offset at 100% (its sign is the direction)."""
    k = max(1, min(100, pct)) / 100
    span = abs(full)
    off = SLOWEST_US + (span - SLOWEST_US) * k * k
    return int(off if full >= 0 else -off)


def set_speed(pct, reels):
    global SPEED_PCT, STEP_MS
    SPEED_PCT = max(1, min(100, pct))
    for r in reels:
        if isinstance(r, ContinuousReel):
            r.set_speed(SPEED_PCT)
    # positional servos: 100% = 40 ms per symbol, 1% = 300 ms
    STEP_MS = int(300 - 260 * (SPEED_PCT - 1) / 99)


def report(reels):
    print("REELS %d %d %d SPEED %d" % (tuple(1 if r.spinning else 0 for r in reels) + (SPEED_PCT,)))


# ---------------------------------------------------------------- hardware, built from the live pin map
REELS = []                         # the three reels (same list object for the whole run)
BTN = {}                           # internal pin name -> Button
PAY = [None]                       # Payout
SND = [None]                       # sound.Sound, or None when there is no audio pin / sound.py
KNOB = [None]                      # VolumeKnob, or None when no knob pin is set
_mode_now = ["pachislo"]           # "pachislo" (STANDALONE) or "app" (DIAG) right now
_app_seen = [0]                    # last time a line arrived over USB
_round = [False]                   # DIAG: a spin round is in progress
_uptime = [0, 0]                   # ms since power-up, last tick


def build_hw():
    """(Re)creates everything that uses a pin: LED strip, servos, buttons, payout output."""
    global strip, SERVO_PINS
    for r in REELS:
        r.servo.release()
    if PAY[0]:
        PAY[0].release()
    if strip:
        strip.close()
    SERVO_PINS = (PINS["servo1"], PINS["servo2"], PINS["servo3"])
    strip = Strip(PINS["led"])
    Reel = ContinuousReel if SERVO_MODE == "continuous" else PositionalReel
    REELS[:] = [Reel(i) for i in range(3)]
    BTN.clear()
    for key, name in PIN_ROLES:
        if name not in ("servo1", "servo2", "servo3", "led", "motor", "audio", "knob"):
            BTN[name] = Button(PINS[name], key, SPIN_DEBOUNCE_MS if name in ("lever", "maxbet", "bet") else DEBOUNCE_MS)
    PAY[0] = Payout(REELS) if PAYOUT_ENABLED else None
    if _game:
        _game.payout = PAY[0]
    if SND[0]:
        SND[0].close()
        SND[0] = None
    KNOB[0] = None
    if PINS.get("knob") is not None:
        try:
            KNOB[0] = VolumeKnob(PINS["knob"])
        except Exception as e:
            print("KNOB: off (%s)" % e)
    if sound and PINS.get("audio") is not None:
        try:
            SND[0] = sound.Sound(PINS["audio"], CFG["volume"], CFG["sound_on"], bits=CFG["pwm_bits"])
        except Exception as e:
            print("SOUND: off (%s)" % e)


def outputs_off():
    """Reels to their stop pulse and then limp, motor off, LEDs dark."""
    for r in REELS:
        r.spinning = False
        r.out(r.neutral)
    time.sleep_ms(100)
    for r in REELS:
        r.servo.off()
    if PAY[0] and PAY[0].out:
        PAY[0].out.value(0)
    strip.blank()
    strip.wait()


def start_reels(i=None):
    """i = reel index 0-2, or None for every reel that is stopped."""
    started = [n for n in (range(3) if i is None else (i,)) if REELS[n].start()]
    if not started:
        return
    print("SPIN reel", " ".join(str(n + 1) for n in started))
    sfx("reel_start", P_REEL)
    sfx("reel_tick", P_TICK, loop=True, queue=True)
    if not _round[0]:
        lights_event("spin")
    _round[0] = True


def stop_reels(i=None):
    """i = reel index 0-2, or None for all spinning reels."""
    stopped = [n for n in (range(3) if i is None else (i,)) if REELS[n].stop()]
    if not stopped:
        return
    print("STOP reel", " ".join(str(n + 1) for n in stopped))
    sfx("reel_stop_%d" % (stopped[-1] + 1), P_REEL)
    if not any(r.spinning for r in REELS):
        sfx("reels_stopped", P_REEL, queue=True)
    else:
        sfx("reel_tick", P_TICK, loop=True, queue=True)
    _flash_at[0] = time.ticks_ms()


def switch_mode(now):
    """MODE standalone/pachislo = the game; diag = app control, back to standalone after APP_TIMEOUT_MS of
    serial silence; app = app control until told otherwise; auto = app control while lines keep arriving."""
    global MODE
    quiet = time.ticks_diff(now, _app_seen[0]) > APP_TIMEOUT_MS
    if MODE == "diag" and quiet:
        MODE = "standalone"
        print("EVT:MODE:STANDALONE")
    want = "app" if MODE == "app" or (MODE in ("diag", "auto") and not quiet) else "pachislo"
    if want == _mode_now[0]:
        return
    _mode_now[0] = want
    for r in REELS:                                # a half-played round never carries over
        r.stop()
    _round[0] = False
    if _game.state == "spin":
        _game.credits += _game.bet                 # refund the bet
        _game.bet = 0
    print("MODE", want)
    if want == "pachislo":
        _game._wait()
    else:
        _game.state = "ready" if _game.credits else "attract"
        lights_event("idle")
        _game.report()


# ---------------------------------------------------------------- service protocol
class ProtoError(Exception):
    pass


def _reel_arg(s, allow_all=True):
    s = s.strip().upper()
    if s == "ALL" and allow_all:
        return None
    if s in ("1", "2", "3"):
        return int(s) - 1
    raise ProtoError("BAD_REEL")


def state_line():
    pins = ",".join(str(-1 if PINS.get(n) is None else PINS[n]) for _, n in PIN_ROLES)
    trims = ",".join(str(v) for t in CFG["servo_trims"] for v in t)
    return ("STATE:MODE=%s,LEDS=%d,BRI=%d,PRESET=%s,PINS=%s,TRIMS=%s,UPTIME=%d,DIRTY=%d,SERVO=%s,"
            "SND=%d,VOL=%d,AUDIO=%s,PWM=%d,ATR=%d,STOP=%s,SPINMS=%d") % (
        "DIAG" if _mode_now[0] == "app" else "STANDALONE", NUM_LEDS, BRI, CFG["preset_id"], pins, trims,
        _uptime[0] // 1000, 1 if _dirty[0] else 0, "CONT" if SERVO_MODE == "continuous" else "POS",
        1 if CFG["sound_on"] else 0, CFG["volume"], audio_status(), CFG["pwm_bits"],
        1 if CFG["attract_sound"] else 0, CFG["stop_mode"].upper(), CFG["spin_ms"])


def protocol(line):
    """One upper-case protocol line -> prints exactly one OK:/ERR:/PONG:/STATE: reply."""
    parts = line.split(":")
    head = parts[0].strip().upper()
    sub = parts[1].strip().upper() if len(parts) > 1 else ""
    try:
        reply = _protocol(head, sub, parts)
    except ProtoError as e:
        reply = "ERR:" + e.args[0]
    except (ValueError, IndexError):
        reply = "ERR:BAD_ARGS"
    if reply and reply.startswith("ERR:"):
        sfx("error_beep")
    print(reply)


def _protocol(head, sub, parts):
    global MODE
    game = _game if _mode_now[0] == "pachislo" else None
    if head == "PING":
        return "PONG:FW=" + FW_VERSION
    if head == "GET" and sub == "STATE":
        return state_line()
    if head == "MODE":
        if sub == "STANDALONE":
            MODE = "standalone"
        elif sub == "DIAG":
            MODE = "diag"
        else:
            raise ProtoError("BAD_MODE")
        switch_mode(_app_seen[0])
        return "OK:MODE=" + sub
    if head in ("SPIN", "STOP"):
        i = _reel_arg(sub)
        if game:                                   # STANDALONE: the app's buttons play the game
            print("CMD", ":".join(parts))
            if head == "SPIN":
                game.lever()                       # needs a bet on, like the cabinet's spin button
            else:
                for n in (range(3) if i is None else (i,)):
                    game.stop(n)
        elif head == "SPIN":
            start_reels(i)
        else:
            stop_reels(i)
        return "OK:%s:%s" % (head, sub)
    if head == "JOG":
        i = _reel_arg(sub, False)
        r = REELS[i]
        if r.busy():
            raise ProtoError("REEL_BUSY")
        t = CFG["servo_trims"][i]
        t[2] = max(t[0], min(t[1], t[2] + int(parts[2])))
        _dirty[0] = True
        r.apply_trim()
        r.out(t[2])                                # hold the new stop pulse so creep can be seen
        return "OK:JOG:%d:%d" % (i + 1, t[2])
    if head == "LED":
        arg = parts[2].strip()
        if sub == "PRESET":
            if not set_show(arg.lower()):
                raise ProtoError("UNKNOWN_PRESET")
            return "OK:PRESET=" + arg.lower()
        if sub == "BRI":
            v = int(arg)
            if not 0 <= v <= 255:
                raise ProtoError("BAD_BRI")
            set_bri(v)
            return "OK:BRI=%d" % v
        if sub == "TEST":
            k = arg.upper()
            if k != "WALK" and k not in TEST_COLORS:
                raise ProtoError("BAD_TEST")
            ruler_off()
            _test[0], _test[1] = k, time.ticks_ms()
            return "OK:TEST=" + k
        raise ProtoError("UNKNOWN_CMD")
    if head == "CFG":
        if sub == "LEDS":
            n = int(parts[2])
            if not 1 <= n <= MAX_LEDS:
                raise ProtoError("BAD_LED_COUNT")
            ruler_off()
            set_leds(n)
            return "OK:LEDS=%d" % n
        if sub == "PINS":
            new = dict(PINS)
            for item in parts[2].split(","):
                k, _, v = item.partition("=")
                k, v = k.strip().upper(), v.strip().upper()
                name = NAME_FOR.get(k)
                if name is None:
                    raise ProtoError("UNKNOWN_PIN:" + k)
                new[name] = None if v in ("-1", "NONE", "") else int(v[2:] if v.startswith("GP") else v)
            err = apply_pins(new)
            if err:
                raise ProtoError(err)
            return "OK:PINS"
        if sub == "TRIM":
            i = _reel_arg(parts[2], False)
            t = [int(v) for v in parts[3].split(",")]
            if trim_error(t):
                raise ProtoError("BAD_TRIM")
            if REELS[i].busy():
                raise ProtoError("REEL_BUSY")
            CFG["servo_trims"][i] = t
            _dirty[0] = True
            REELS[i].apply_trim()
            return "OK:TRIM:%d" % (i + 1)
        if sub == "STOPMODE":                      # SKILL (STOP buttons) or AUTO (stops by itself)
            v = parts[2].strip().upper()
            if v not in ("SKILL", "AUTO"):
                raise ProtoError("BAD_ARG")
            CFG["stop_mode"] = v.lower()
            _dirty[0] = True
            return "OK:STOPMODE=" + v
        if sub == "SPINTIME":
            v = int(parts[2])
            if not 1_000 <= v <= 10_000:
                raise ProtoError("BAD_ARG")
            CFG["spin_ms"] = v
            _dirty[0] = True
            return "OK:SPINTIME=%d" % v
        if sub == "SAVE":
            save_config()
            return "OK:SAVED"
        if sub == "RESET":
            if any(r.busy() for r in REELS):
                raise ProtoError("REELS_BUSY")
            d = default_config()
            CFG["servo_trims"] = d["servo_trims"]
            set_bri(d["max_brightness"])
            ruler_off()
            set_leds(d["led_count"])
            set_show(d["preset_id"])
            CFG["sound_on"], CFG["volume"], CFG["pwm_bits"] = d["sound_on"], d["volume"], d["pwm_bits"]
            CFG["attract_sound"] = d["attract_sound"]
            CFG["stop_mode"], CFG["spin_ms"] = d["stop_mode"], d["spin_ms"]
            apply_pins(d["pin_map"])
            if SND[0]:
                SND[0].set_on(CFG["sound_on"])
                SND[0].set_volume(CFG["volume"])
                SND[0].set_bits(CFG["pwm_bits"])
            for r in REELS:
                r.apply_trim()
            save_config()
            return "OK:RESET"
        raise ProtoError("UNKNOWN_CMD")
    if head == "SND":
        if sub in ("ON", "OFF"):
            CFG["sound_on"] = sub == "ON"
            _dirty[0] = True
            if SND[0]:
                SND[0].set_on(CFG["sound_on"])
            return "OK:SND=" + sub
        if sub == "VOL":
            v = int(parts[2])
            if not 0 <= v <= 10:
                raise ProtoError("BAD_VOL")
            CFG["volume"] = v
            _dirty[0] = True
            if SND[0]:
                SND[0].set_volume(v)
                SND[0].play(clip_for("button_click") or "button_click", P_BIG)     # so the new level can be heard
            return "OK:VOL=%d" % v
        if sub == "STOP":
            if SND[0]:
                SND[0].silence()
            return "OK:SND=STOP"
        if sub == "ATTRACT":                       # the idle jingle every 2 minutes: SND:ATTRACT:ON|OFF
            v = parts[2].strip().upper()
            if v not in ("ON", "OFF"):
                raise ProtoError("BAD_ARG")
            CFG["attract_sound"] = v == "ON"
            _dirty[0] = True
            return "OK:ATTRACT=" + v
        if sub == "DIAG":
            if not SND[0]:
                raise ProtoError("AUDIO_" + audio_status())
            return "OK:DIAG:" + SND[0].diag()
        if sub == "PWM":                           # carrier: 8 = 488 kHz, 9 = 244 kHz, 10 = 122 kHz
            b = int(parts[2])
            if b not in (8, 9, 10):
                raise ProtoError("BAD_PWM")
            CFG["pwm_bits"] = b
            _dirty[0] = True
            if SND[0]:
                SND[0].set_bits(b)
                return "OK:PWM=%d,KHZ=%d" % (b, SND[0].carrier_khz())
            return "OK:PWM=%d" % b
        if sub == "TEST":
            name = parts[2].strip().lower()
            if not SND[0]:
                raise ProtoError("AUDIO_" + audio_status())
            if not CFG["sound_on"]:
                raise ProtoError("SOUND_OFF")
            if not clip_ok(name) or not clip_exists(name):
                raise ProtoError("UNKNOWN_CLIP")
            SND[0].missing.discard(name)
            SND[0].play(name, P_BIG + 1)
            if name in SND[0].missing:
                raise ProtoError("CLIP_MISSING:" + name)
            return "OK:TEST=" + name
        if sub == "CLIPS":
            out = []
            try:
                for n in sorted(os.listdir(SFX_PATH[:-1])):
                    if n.endswith(".wav"):
                        out.append("%s=%d" % (n[:-4], os.stat(SFX_PATH + n)[6]))
            except OSError:
                pass                                       # no sfx/ folder yet
            return "OK:CLIPS:FREE=%d:%s" % (free_bytes(), ",".join(out))
        if sub == "MAPS":
            return "OK:MAPS:" + ",".join("%s=%s" % (e, c or "-") for e, c in sorted(SOUND_MAP.items()))
        if sub == "MAP":
            ev = parts[2].strip().lower()
            clip = parts[3].strip().lower()
            if ev not in SFX_CLIPS:
                raise ProtoError("UNKNOWN_EVENT")
            if clip == ev:
                SOUND_MAP.pop(ev, None)
            elif clip == "-":
                SOUND_MAP[ev] = ""
            elif clip_ok(clip) and clip_exists(clip):
                SOUND_MAP[ev] = clip
                if SND[0]:
                    SND[0].missing.discard(clip)
            else:
                raise ProtoError("UNKNOWN_CLIP")
            save_sound_map()
            return "OK:MAP=%s:%s" % (ev, SOUND_MAP.get(ev, ev) or "-")
        if sub == "RESETMAP":
            SOUND_MAP.clear()
            save_sound_map()
            return "OK:RESETMAP"
        if sub == "DEL":
            clip = parts[2].strip().lower()
            if not clip.startswith("c_") or not clip_ok(clip):
                raise ProtoError("BUILTIN_CLIP")          # the built-in clips stay, so every event has a fallback
            if SND[0] and SND[0].name == clip:
                SND[0].silence()
            try:
                os.remove(SFX_PATH + clip + ".wav")
            except OSError:
                raise ProtoError("UNKNOWN_CLIP")
            for ev in [e for e, c in SOUND_MAP.items() if c == clip]:
                del SOUND_MAP[ev]
            save_sound_map()
            return "OK:DEL=" + clip
        raise ProtoError("UNKNOWN_CMD")
    if head == "SYS" and sub == "BOOTSEL":
        print("OK:REBOOTING_BOOTSEL")
        time.sleep_ms(200)                         # let the reply reach the phone before USB goes away
        outputs_off()
        machine.bootloader()
    raise ProtoError("UNKNOWN_CMD")


# ---------------------------------------------------------------- older lowercase commands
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
    if game and cmd in ("spin", "start", "spinall", "startall", "lever", "stop", "stopall", "stop1", "stop2",
                        "stop3", "spin1", "spin2", "spin3", "start1", "start2", "start3", "bet", "maxbet", "cashout"):
        print("CMD", cmd)            # says a game action came over USB, not from a cabinet button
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
            if arg in ("auto", "app", "pachislo", "standalone", "diag"):
                MODE = arg
            else:
                err = "mode is standalone, diag, auto, app or pachislo"
        _game.report()
    elif cmd in ("bet", "maxbet", "cashout"):
        err = "%s works in standalone mode (\"mode standalone\")" % cmd
    elif cmd == "pins":
        print(pins_line())
    elif cmd == "pinmap":
        err = pinmap_cmd(parts[1:])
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
        if not set_show(arg):
            print("error shows are:", " ".join(SHOWS), "auto", " ".join(PRESETS))
            return
    elif cmd == "speed" and arg:
        try:
            v = int(float(arg))
        except ValueError:
            print("error speed takes a percent, e.g. speed 60")
            return
        if v > 100:                  # old style: a pulse offset in us (e.g. "speed 450")
            v = int(100 * max(0, (v - SLOWEST_US) / max(1, CONTINUOUS_SPAN_US - SLOWEST_US)) ** 0.5)
        set_speed(v, reels)
    elif cmd == "leds" and arg:
        try:
            n = int(arg)
        except ValueError:
            print("error leds takes a number, e.g. leds 230")
            return
        ruler_off()
        set_leds(n)
        save_config()
        print("LEDS %d" % NUM_LEDS)
    elif cmd == "ruler":
        if arg == "off":
            ruler_off()
        else:
            ruler_on()
    elif cmd == "brightness" and arg:
        try:
            set_bri(max(0.0, min(1.0, float(arg))) * 255)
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


def main():
    global _show, _game
    load_presets()
    load_sound_map()
    _show = Show(time.ticks_ms())
    build_hw()
    strip.blank()
    if not set_show(CFG["preset_id"]):
        set_show("auto")
    _dirty[0] = False
    inputs = [Input(p, n, m) for p, (n, m) in INPUTS.items()]
    uart = None
    if USE_UART:
        try:
            uart = machine.UART(UART_ID, baudrate=UART_BAUD, tx=machine.Pin(UART_TX), rx=machine.Pin(UART_RX))
        except Exception as e:
            print("UART off:", e)
    _game = Pachislo(REELS, PAY[0])
    usb_pending, uart_pending = [""], [""]
    _app_seen[0] = time.ticks_add(time.ticks_ms(), -APP_TIMEOUT_MS - 1)
    _uptime[1] = time.ticks_ms()
    _attract_sfx[0] = time.ticks_add(time.ticks_ms(), -ATTRACT_SOUND_MS + 5_000)   # first jingle 5 s after power-up

    def usb_read():
        s = ""
        while _poll and len(s) < 128 and _poll.poll(0):
            s += sys.stdin.read(1)
        return s

    def uart_read():
        if uart and uart.any():
            try:
                return uart.read().decode()
            except Exception:
                return None
        return None

    print("PONG:FW=" + FW_VERSION)
    print("HELLO picoslot %d %s %d" % (VERSION, SERVO_MODE, NUM_LEDS))
    print("Slot machine ready in STANDALONE mode (BET, LEVER, STOP 1-3). Service commands: PING, GET:STATE, MODE:DIAG ...")
    print(pins_line())

    try:
        while True:
            now = time.ticks_ms()
            _uptime[0] += time.ticks_diff(now, _uptime[1])
            _uptime[1] = now
            before = [r.spinning for r in REELS]
            switch_mode(now)
            pach = _mode_now[0] == "pachislo"
            b = BTN
            bet_p, lever_p, max_p = b["bet"].pressed(), b["lever"].pressed(), b["maxbet"].pressed()
            cash_p, reset_p = b["cashout"].pressed(), b["reset"].pressed()
            if b["volup"].pressed():
                change_volume(CFG["volume"] + 1)
            if b["voldn"].pressed():
                change_volume(CFG["volume"] - 1)
            if KNOB[0]:
                kv = KNOB[0].poll()
                if kv is not None:
                    change_volume(kv, click=False)
            stops = [b["stop1"].pressed(), b["stop2"].pressed(), b["stop3"].pressed()]
            payout = PAY[0]
            if pach:
                if bet_p:
                    _game.add_bet(1)
                if lever_p:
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
                if b["reset"].held(RESET_HOLD_MS):
                    _game.next_odds()
            else:
                if lever_p:                        # only the spin button spins (BET no longer does)
                    start_reels(None)
                for i, p in enumerate(stops):
                    if p:
                        stop_reels(i)
                if reset_p:
                    stop_reels(None)
                if cash_p and payout:
                    payout.fire("button")
            for inp in inputs:
                inp.poll(now, lights_event)
            for line in read_lines(usb_read, usb_pending):
                _app_seen[0] = time.ticks_ms()
                switch_mode(_app_seen[0])
                line = line.strip()
                if line[:1].isupper():
                    protocol(line)
                else:
                    command(line.lower(), REELS, start_reels, stop_reels, PAY[0])
            for line in read_lines(uart_read, uart_pending):
                lights_event(line)
            for r in REELS:
                r.update()
            if [r.spinning for r in REELS] != before:
                report(REELS)       # tells the app about cabinet buttons too
            if PAY[0]:
                PAY[0].update()
            if SND[0]:
                SND[0].update()
            if pach:
                _game.update()
            # DIAG round over: check for a line-up, otherwise calm the lights down.
            elif _round[0] and not any(r.spinning for r in REELS):
                _round[0] = False
                if PAY[0] and PAYOUT_ON_LINE_UP and SERVO_MODE == "positional" and all_lined_up(REELS):
                    PAY[0].fire("all reels lined up")
                else:
                    lights_event("idle")
            draw_frame()
            if SND[0]:
                SND[0].update()     # again: a long LED frame must not starve the sound
            time.sleep_ms(LOOP_MS)
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        # Any exit, a crash too: stop the sound DMA, or it keeps looping the last 128 ms of sound.
        if SND[0]:
            try:
                SND[0].close()
            except Exception:
                pass
            SND[0] = None
        try:
            outputs_off()
        except Exception:
            pass


def all_lined_up(reels):
    return all(r.symbol == reels[0].symbol for r in reels)


main()
