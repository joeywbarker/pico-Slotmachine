# 🎰 Pico Slot

Phone controller for the one-Pico slot machine (3 servo reels + LED light show) over USB-C.

## What's new

- **Stand-alone pachislo game.** With the phone unplugged, the cabinet plays a skill-stop game on its own:
  BET (your old START) drops in play tokens 1-3, the LEVER spins (or hold BET), STOP 1/2/3 stop each reel, and the
  lights show win, regular bonus, big bonus (with free bonus games) or loss. CASH OUT (old PAYOUT) empties the meter.
  Credits are pretend tokens, just for fun.
- **Pachislo card** in the app: credit meter, who owns the cabinet buttons (Auto / App control / Pachislo game),
  BET / MAX BET / LEVER / CASH OUT / Reset buttons and an odds level slider.
- **New light shows:** pachi attract, spin chase, win strobe, bonus jackpot, bonus games, reach, regular bonus, loss.
- **Light pattern editor:** make your own (9 animations, speed, 3 colours, live preview), try it on the strip,
  save it to the Pico and pick which game moment uses it.
- **Pin map:** all GPIOs in one block at the top of `main.py`, and changeable from the app (Pico card → Pin map).

## Install

1. Download the **.apk** below (under *Assets*) and open it. It installs over the old version.
2. Plug in the Pico, tap **Connect**, then **Install controller on the Pico** (slot program v4).

New optional wiring: LEVER on GP3, MAX BET on GP4, RESET on GP5 (each to G). Everything works without them.

Not yet tested on real hardware.
