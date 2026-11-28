# 🎰 Pico Slot

Phone controller for the one-Pico slot machine (3 servo reels + LED light show) over USB-C.

## What's new

- **The app's buttons now work with the reels.** The Pico answers every command, and the app checks on connect that the
  slot program is really running. If it's an older program, or the Pico is sitting at the MicroPython `>>>` prompt,
  the app tells you (and restarts it for you when it can). Tap **Install controller on the Pico** once after updating.
- **New controls:** SPIN ALL and STOP ALL, plus START and STOP for each of the 3 reels, with a live
  Spinning / Stopped light for each reel (it follows the cabinet buttons too).
- **Spin speed works while spinning,** as a percent. The old slider only moved between speeds the servos can't tell apart.
- **Restart the program** button, and a warning in the console if the Pico ever doesn't answer a button.

## Install

1. Download the **.apk** below (under *Assets*) on your phone and open it. It installs over the old version.
2. Plug the slot machine Pico (running MicroPython) into the phone with a USB-C OTG cable and tap **Connect**.
3. Tap **Install controller on the Pico** to put the new program (`combined/main.py`) on it. Needed once after this update.

The PAYOUT button is a novelty effect only: no money, credits or odds.

Not yet tested on real hardware.
