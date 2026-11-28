# 🎰 Pico Slot

Service, calibration and diagnostics console for the one-Pico slot machine (3 servo reels + LED light show) over USB-C.

## What's new (slot firmware 2.0.0)

- **The cabinet starts on its own.** At power-up the Pico loads its saved settings (`config.json`) and goes straight
  into Standalone pachislo mode. Nothing waits for the phone.
- **The app reads the Pico, not the other way round.** On connect it asks `PING` and `GET:STATE` and fills every slider,
  pin dropdown and LED count from the Pico's answer. A status bar shows `Connected (FW v2.0.0 • up 1h 02m)`, and
  **\* Unsaved Changes** whenever the live settings differ from the Pico's flash.
- **3 tabs:**
  - **Bench & Play:** SPIN ALL / STOP ALL and STOP 1-3 in thumb reach with haptics, light preset chips, master
    brightness, spin speed, Standalone / Diagnostic mode, the pachislo meter and your custom light patterns.
  - **Calibration:** Min / Max / Stop servo trims per reel with JOG buttons, a pin mapper that greys out used GPIOs,
    blocks GP23-25 and warns about servos sharing a PWM slice, LED count and ruler, **Save to Pico Flash**,
    **Reset Defaults**, and named profiles kept on the phone.
  - **Diagnostics:** live button monitor (Diagnostic Mode), red / green / blue / walking pixel / blackout strip tests,
    **Reboot to BOOTSEL & Open Pico Flasher**, Install controller, and a collapsible serial console with a send box.
- **Flash is only written when you tap Save** (or Reset Defaults).
- **LEDs:** brightness is a 0-255 cap (default 100, about 40%), and the strip is driven by PIO + DMA in the background.

## Wiring change

Default servo pins are now **GP0 / GP2 / GP4** (one per PWM slice) and **MAX BET moves to GP1**. Move the reel 2 and
reel 3 servo signal wires and the MAX BET wire, or pick your own pins on the Calibration tab and Save.

## Install

1. Download the **.apk** below (under *Assets*) and open it. It installs over the old version.
2. Plug in the Pico, then on the **Diagnostics** tab tap **Install controller on the Pico** (slot firmware 2.0.0).
