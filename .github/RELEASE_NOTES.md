# 🎰 Pico Slot

Phone controller for the one-Pico slot machine (3 servo reels + LED light show) over USB-C.

## What's new

- **LED count setting.** The program used to light only the first 100 LEDs. Type your strip's real count in
  **Light show → LED count** and tap **Set** (up to 1000). The Pico remembers it, even after power-off.
- **Show ruler** lights every 10th LED red, every 50th blue and every 100th green for 30 seconds, so you can count the strip.
  The last lit LED is your count.
- The app tells you when the Pico has an older slot program than the one inside the app.

Earlier in this version line: SPIN ALL / STOP ALL, Start and Stop for each reel with live Spinning / Stopped lights,
a speed slider that works mid-spin, and a check on connect that the slot program is running.

## Install

1. Download the **.apk** below (under *Assets*) on your phone and open it. It installs over the old version.
2. Plug in the Pico, tap **Connect**, then **Install controller on the Pico** (needed once for the LED count).

**Power:** more LEDs draw more current. At the default 15% brightness, 230 LEDs can pull around 2 A on full white,
so use a proper 5 V supply for the strip rather than the phone.

The PAYOUT button is a novelty effect only: no money, credits or odds.

Not yet tested on real hardware.
