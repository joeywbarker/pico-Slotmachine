# Claude Code Implementation Spec: Pico Slot & Pico Flasher Integration

## Role & Execution Rules
You are implementing production refinements across two existing, hardware-verified repositories:
1. `pico-Slotmachine` (Raspberry Pi Pico firmware + "Pico Slot" Android app)
2. `picoflasher` (Android UF2 flasher app)

**Token & Execution Efficiency Rules:**
- Inspect the existing file tree and read relevant files in batches before making edits.
- Preserve all working core logic (`Spin All`, `Stop All`, per-reel `Start/Stop`, standalone Pachislo mode, LED animations).
- Do not add placeholder comments, TODOs, or unrequested dependencies.
- Verify compilation/build scripts after edits.

---

## System Context & Power Architecture
- **Hardware:** Raspberry Pi Pico (RP2040), 3× MG90S servos, 200-LED WS2812B strip, physical skill-stop/spin buttons.
- **Power Isolation:** High-current 5V PSU powers LEDs + servos externally. Pico is powered *exclusively* via cabinet 5V (`VSYS`) in standalone mode OR *exclusively* via Android phone USB-C (`VBUS`) in service/diagnostic mode (never simultaneously).
- **Primary Use Case:** Cabinet runs unplugged in Standalone Pachislo Mode 95% of the time. The Android app is an occasional **service, calibration, and diagnostics console**.

---

## Part 1: Pico Firmware (`pico-Slotmachine` Firmware)

### 1. Non-Blocking Boot & Standalone Default
- Remove any blocking USB serial waits (`while (!Serial)` or blocking stdin waits) on startup.
- On boot: immediately load saved config from non-volatile flash (or initialize defaults if checksum/magic byte is invalid), apply pin assignments, set LED brightness cap, and start **Standalone Pachislo Mode** immediately.
- Poll USB serial non-blockingly inside the main loop; never stall servo PWM updates or button debouncing.

### 2. Hardware Resource & Power Guardrails
- **PWM Slice Separation:** Ensure default and validated servo pins reside on distinct RP2040 PWM slices (e.g., GP0, GP2, GP4 — never paired pins like GP0+GP1).
- **PIO / Non-Blocking LEDs:** Ensure the 200-LED strip updates without blocking servo timing, and enforce a configurable `max_brightness` cap (default ≤ 40% / ~100/255) saved in flash to prevent full-white current spikes.

### 3. Non-Volatile Flash Config Schema
Persist a versioned config struct/JSON in flash (`magic`, `version`, `led_count`, `max_brightness`, `preset_id`, `servo_trims[3]` [min/max/stop/neutral pulse µs], `pin_map` [S1, S2, S3, LED, B1, B2, B3, SPIN_BTN]).
- Only write to flash when explicitly commanded (`CFG:SAVE\n`) to avoid flash wear.

### 4. Newline-Delimited USB Serial Protocol (`115200 baud`, `\n` terminated)
Implement/standardize these exact handlers (reply `OK:<MSG>\n` or `ERR:<REASON>\n`):
- `PING\n` -> `PONG:FW=<ver>\n`
- `GET:STATE\n` -> `STATE:MODE=<STANDALONE|DIAG>,LEDS=<n>,BRI=<0-255>,PRESET=<id>,PINS=<csv>,TRIMS=<csv>,UPTIME=<sec>\n`
- `MODE:<STANDALONE|DIAG>\n` -> Switches active mode (auto-revert to `STANDALONE` if USB serial disconnects/DTR drops).
- `SPIN:<ALL|1|2|3>\n` & `STOP:<ALL|1|2|3>\n` -> Reel control.
- `JOG:<1|2|3>:<delta_us>\n` -> Micro-step servo pulse for physical calibration.
- `LED:PRESET:<id>\n`, `LED:BRI:<0-255>\n`, `LED:TEST:<RED|GREEN|BLUE|WALK|OFF>\n`
- `CFG:LEDS:<1-300>\n`
- `CFG:PINS:S1=<g>,S2=<g>,S3=<g>,LED=<g>,B1=<g>,B2=<g>,B3=<g>,BS=<g>\n` (Validate no duplicate GPIOs and reject reserved pins `GP23, GP24, GP25` before applying).
- `CFG:TRIM:<1|2|3>:<min_us>,<max_us>,<stop_us>\n`
- `CFG:SAVE\n` -> Commit active config to flash.
- `CFG:RESET\n` -> Restore factory defaults and save to flash.
- `SYS:BOOTSEL\n` -> Acknowledge `OK:REBOOTING_BOOTSEL\n`, flush serial, and invoke `reset_usb_boot(0, 0)` (C++) or `machine.bootloader()` (MicroPython) so the user can flash firmware without opening the cabinet.

---

## Part 2: "Pico Slot" Android App (`pico-Slotmachine` Android)

### 1. Connection & Auto-Sync Lifecycle
- On USB attach/connect: automatically send `PING\n` followed by `GET:STATE\n`.
- Populate all UI sliders, pin dropdowns, LED count, and mode toggles **from the Pico's live response** so the app never overwrites saved flash settings on connect.
- Display a persistent top status bar: `Connected (FW vX.X • Uptime)` or `Disconnected — Tap to Connect`, plus an unsaved-changes badge (`* Unsaved Changes`) whenever local edits differ from Pico flash.

### 2. Service-Oriented Navigation (3 Tabs + Diagnostics Drawer)
Restructure the UI around occasional maintenance & calibration:
1. **Bench & Play Tab:**
   - Ergonomic bottom-half controls: `SPIN ALL`, `STOP ALL`, and 3 aligned `STOP 1 / STOP 2 / STOP 3` buttons with haptic feedback (`HapticFeedbackConstants.VIRTUAL_KEY`).
   - Horizontal quick-select chip bar for LED presets + Master Brightness slider.
   - Mode toggle (`Standalone Mode` vs. `Diagnostic Mode`).
2. **Calibration & Pinout Tab:**
   - Per-reel servo pulse trim sliders (`Min`, `Max`, `Stop/Neutral`) with live `JOG` test buttons.
   - Pinout mapper dropdowns with **client-side conflict validation**: disable already-assigned GPIOs, block `GP23–GP25`, and show a non-blocking warning badge if two servos share an RP2040 PWM slice (`0/1`, `2/3`, `4/5`, etc.).
   - Explicit **"Save to Pico Flash"** button (`CFG:SAVE\n`) and **"Reset Defaults"** button with confirmation dialog.
   - Local JSON profile save/load (e.g., *"Main Cabinet 200-LED"* vs. *"Bench Test"*).
3. **Diagnostics & Firmware Tab:**
   - **Live Input Monitor:** Virtual indicator pills for physical buttons (`B1`, `B2`, `B3`, `Spin`) driven by lightweight button-event packets (`EVT:BTN:<id>:<0|1>\n`) when in `DIAG` mode.
   - **LED Strip Strip-Test Buttons:** One-tap `Red`, `Green`, `Blue`, `Walking Pixel`, and `Blackout` triggers.
   - **"Reboot to BOOTSEL & Open Pico Flasher" Button:** Sends `SYS:BOOTSEL\n`, waits 500ms, and launches `picoflasher` via Android package `Intent` (with graceful fallback toast if not installed).
   - Collapsible raw USB serial TX/RX console log.

---

## Part 3: "Pico Flasher" Android App Hardening (`picoflasher`)
Review `picoflasher` and ensure these 4 safeguards are present during `.uf2` flashing:
1. **Foreground Service + `PARTIAL_WAKE_LOCK`:** Hold during active `.uf2` write so Android screen timeout or app switch cannot abort a flash mid-stream.
2. **BOOTSEL Mount Polling:** After reboot/attach, poll up to 5 seconds (250ms intervals) for `INFO_UF2.TXT` to become readable via SAF/USB OTG before validating board model (`RP2040` vs `RP2350`) and UF2 family ID (`0xe48bff56` vs `0xe48bff59`/`0xe48bff5a`).
3. **512-Byte Aligned Sequential Writes:** Stream `.uf2` blocks sequentially in exact 512-byte chunks without buffering/reordering so the Pico's ROM bootloader auto-reboots cleanly on the final block.
4. **Intent Receiver:** Expose a standard launch intent so `Pico Slot` can hand off directly after triggering `SYS:BOOTSEL`.

---

## Deliverables Expected from Claude Code
1. Summary of files inspected and modified across both projects.
2. Updated Pico firmware implementing the non-blocking boot, flash persistence, PWM slice validation, and full serial protocol.
3. Updated `Pico Slot` Android UI and USB serial state manager reflecting the 3-tab service layout and `Pico Flasher` handoff.
4. Hardened `Pico Flasher` `.uf2` transfer service.
