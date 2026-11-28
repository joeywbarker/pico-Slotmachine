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
