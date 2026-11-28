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
