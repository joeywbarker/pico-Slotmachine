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
