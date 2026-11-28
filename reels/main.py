# main.py  -  3-reel slot machine controller for Raspberry Pi Pico / RP2040 (MicroPython)
#
#   START button  -> all three reels start spinning
#   STOP 1/2/3    -> stops only that reel; the others keep spinning until stopped
#
# Save this file to the Pico as "main.py" so it runs automatically on power-up.
# Run servo_test.py first to find out which kind of MG90S you have.

from machine import Pin, PWM
import sys
import time
import random

try:
    import select
    _poll = select.poll()
    _poll.register(sys.stdin, select.POLLIN)
except Exception:
    _poll = None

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
LIGHTS_SIGNAL_PIN = 12          # GP12 -> lights Pico GP6 (its jackpot input). None = unused.
LIGHTS_SIGNAL_MS = 300          # pulled LOW this long to trigger the lights
PAYOUT_WIGGLE = True            # reels do a little happy dance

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
            time.sleep_ms(150)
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


def read_commands(pending):
    """Words typed over USB serial (Thonny shell or Pico Flasher's Send box)."""
    s = ""
    while _poll and len(s) < 64 and _poll.poll(0):
        s += sys.stdin.read(1)
    pending[0] += s
    lines = pending[0].replace("\r", "\n").split("\n")
    pending[0] = lines.pop()
    return [w.strip().lower() for w in lines if w.strip()]


def all_lined_up(reels):
    return all(r.symbol == reels[0].symbol for r in reels)


def main():
    Reel = ContinuousReel if SERVO_MODE == "continuous" else PositionalReel
    reels = [Reel(i) for i in range(3)]
    start_btn = Button(START_PIN)
    stop_btns = [Button(p) for p in STOP_PINS]
    payout = Payout(reels) if PAYOUT_ENABLED else None
    payout_btn = Button(PAYOUT_BUTTON_PIN) if payout and PAYOUT_BUTTON_PIN is not None else None
    round_active = False
    pending = [""]
    print("Slot reels ready (%s mode). Press START." % SERVO_MODE)
    print("Commands: start, stop1, stop2, stop3, payout")
    if payout and PAYOUT_ON_LINE_UP and SERVO_MODE == "continuous":
        print("Note: line-up payout needs positional servos (360 servos can't tell where they stopped).")

    def start():
        nonlocal round_active
        print("START")
        round_active = True
        for r in reels:
            r.start()

    def stop(i):
        print("STOP reel", i + 1)
        reels[i].stop()

    try:
        while True:
            if start_btn.pressed():
                start()
            for i, b in enumerate(stop_btns):
                if b.pressed():
                    stop(i)
            for cmd in read_commands(pending):
                if cmd == "start":
                    start()
                elif cmd in ("stop1", "stop2", "stop3"):
                    stop(int(cmd[-1]) - 1)
                elif cmd == "payout" and payout:
                    payout.fire("command")
            for r in reels:
                r.update()

            if payout:
                if payout_btn and payout_btn.pressed():
                    payout.fire("button")
                # When the last reel of a round stops, check for a line-up.
                if round_active and not any(r.spinning for r in reels):
                    round_active = False
                    if PAYOUT_ON_LINE_UP and SERVO_MODE == "positional" and all_lined_up(reels):
                        payout.fire("all reels lined up")
                payout.update()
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
        if payout:
            if payout.out:
                payout.out.value(0)
            if payout.signal:
                payout.signal.value(1)
        print("Stopped.")


main()
