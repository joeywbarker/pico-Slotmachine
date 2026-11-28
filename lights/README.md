# Slot machine light show and attract mode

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
