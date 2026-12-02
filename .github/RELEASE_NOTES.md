# 🎰 Pico Slot

Service, calibration and diagnostics console for the one-Pico slot machine (3 servo reels + LED light show) over USB-C.

## What's new (slot firmware 2.4.1): less hiss between sounds, no stutter from repeat presses

- After a sound, the Pico stops its carrier after **2 s** instead of 8 s, so the amp hisses for less time.
- If the same sound is asked for again within 60 ms (a noisy button), the Pico keeps playing it instead of
  restarting it. That restart was a source of stutter.
- **SND:DIAG** (Diagnostics -> Serial console) now shows `LATE=` and `MAXGAP_MS=`. If LATE goes above 0, the sound
  buffer ran dry and a gap was heard. Send that line if the stutter continues.
- For less hiss: GP14 -> 4.7 kOhm -> amp input, with 1 kOhm and 10 nF from the amp input to GND, then Pico volume
  9-10 and the amp knob for loudness.
- Includes everything in 2.4.0 below. Tap **Install controller** once.

## Slot firmware 2.4.0: reels only spin when you press Spin, plus Auto stop mode

- **Reels no longer start by themselves.** Only the spin button (LEVER) starts a spin, and only with a bet on.
  Holding BET for 0.7 s and pressing BET again at 3 used to count as a spin, so a noisy BET wire could bet and spin
  on its own. Both are gone. In Diagnostic Mode the cabinet's BET button no longer spins the reels either. The
  spin button must now read pressed for 80 ms, so a short spike on its wire is ignored. The app's SPIN button in
  Standalone Mode also needs a bet now.
- **Auto stop mode** (Bench & Play → *How the reels stop*): like a regular slot machine. Pull the lever or press
  MAX BET and all 3 reels spin, then stop by themselves. Every spin is different: random stop order, random gaps,
  a random spin time around the one you set (1-10 s), and small wins land on different symbols. A "reach" holds the
  last reel longer. **STOP buttons** keeps the old skill-stop game.
- **Flickering BET / MAX BET:** BET now also needs 80 ms of steady press. A game button that "presses" 5 times in
  2 seconds by itself is ignored for 10 seconds, and the console names its pin (for example
  `BTN MAXBET GP1 is flickering by itself`). That pin's wire needs a look.
- The random numbers now start from a different place at every power-up (they used to repeat the same sequence).
- Tap **Install controller** once. Then pick the mode and tap **Save to Pico Flash** to keep it after power-off.

## Slot firmware 2.3.0: 22 kHz sound with rising runs

- The Pico now outputs sound at a fixed **22 kHz** and can play any clip at any **pitch**. All built-in sounds are
  remade at 22 kHz (950 KB of flash).
- **Bet:** each credit drops a coin one step higher (1-2-3). MAX BET runs all three up quickly.
- **Reel stops:** the same thud, a step higher for each reel.
- **Coin tally:** after a win, one short coin per credit (up to 16) climbs 1-2-3-4 and a step higher each round,
  ending on a ding. Bigger wins run longer and higher.
- Your own sounds at any rate (8, 16 or 22 kHz) still play.
- **Install controller** now checks the Pico's free flash first and stops with a clear message if the update
  doesn't fit, instead of leaving half-copied sounds.
- Tap **Install controller** once (copies the new sounds; takes a few minutes).

## Slot firmware 2.2.4: brighter 16 kHz sounds

- All 20 built-in cabinet sounds are remade at **16 kHz** (they were 8 kHz, which cuts everything above 4 kHz and
  sounds dull and hissy). They now carry sound up to about 7 kHz and are levelled to the same loudness.
- Sounds you add from your phone are converted at 16 kHz too. Your older 8 kHz sounds still play.
- Uses 664 KB of the Pico's flash instead of 342 KB.
- If you fitted three 22 nF caps from L to G, keep only one: three cut everything above ~4 kHz.
- Tap **Install controller** once (it copies the new sounds; takes a couple of minutes).

## The Firmware card tells the truth

- App v1.0.40 already carried slot firmware 2.2.3, but the Diagnostics card still said "this app carries v2.2.2"
  (a stale label). The app now reads the version from the firmware it ships and shows its own app version too.
- If the Pico runs an older firmware than the app carries, the card turns orange and says to tap
  **Install controller**. After the install the header shows **FW v2.2.3**.

## Slot firmware 2.2.3: sounds can't echo any more

- Your video showed one reel tick repeating 8 times, exactly 128 ms apart: the length of the Pico's sound buffer.
  The sound player looped that buffer, so whenever the game loop was late refilling it (for any reason, with the
  app connected too) the last 128 ms of sound played again and again.
- The Pico now wipes each part of the buffer to silence as soon as it has been played. A late game loop gives a
  short gap of silence, never a repeat. Tap **Install controller** once.

## Slot firmware 2.2.2: no more echoing sounds (when the app was closed)

- Sounds played 3-4 times in a row ("dit dit dit"). The game prints a line for every button and result. When the
  phone holds the USB port open but isn't reading (for example, the app was closed with the cable still in), each
  print made the Pico wait up to half a second. The sound player then replayed its last 128 ms of sound until the
  game caught up.
- The Pico now prints only while the app (or Thonny) is talking to it, so it never waits on the USB cable.
  Tap **Install controller** once.

## Slot firmware 2.2.1: the program starts again

- 2.2.0 didn't start after Install controller: the Pico showed `MemoryError: memory allocation failed` and stopped at
  the `>>>` prompt. The program had grown to about 90 KB, too big for MicroPython to compile in the Pico's RAM.
- The app now installs it **precompiled** (`slot.mpy`, made for MicroPython 1.29) plus a tiny `main.py` that loads it,
  so the Pico skips the compile step. Tap **Install controller** once.

## The sound editor (slot firmware 2.2.0)

- New **Sounds** tab. It lists every game moment that makes a sound (coin in, reels start, each reel stop, wins,
  bonus, jackpot, loss, payout, the attract jingle and more). Tap a moment to pick its sound: the original, any other
  built-in sound, one of your own, or silent.
- **📱** plays a sound on the phone so you can hear it first. **🎰** plays it from the cabinet speaker. In the game,
  sounds always come from the cabinet.
- **Add a sound from this phone:** pick any MP3, M4A, OGG, WAV or other audio file. A trim screen shows the waveform.
  Drag the two handles (or slide the whole selection) to keep just the part you want, up to 6 seconds, and play the
  selection on the phone before you save. The app converts it to the cabinet's format (8 kHz mono WAV) and can level
  it to match the built-in sounds. You can trim a saved sound again later.
- Your sounds are copied to the Pico only when a moment uses them. The app checks the Pico's free flash first and
  keeps 100 KB spare. If it doesn't fit, the app tells you, and the sound still plays on the phone.
- **Reset every moment to its built-in sound** puts all the originals back. Your own sounds stay.
- Tap **Install controller** once so the Pico gets firmware 2.2.0. It keeps your sounds and picks.

## Slot firmware 2.1.5: who started that game?

- The cabinet played rounds by itself (BET 3, LEVER, STOP, RESULT). Every game action now prints its source in the
  console: `BTN BET GP6` / `BTN BET GP6 held` for a cabinet button, `CMD maxbet` for a command over USB. Next time it
  happens, the console names the exact pin or command.
- Includes everything in 2.1.4 below. Tap **Install controller** so the Pico gets firmware 2.1.5.

## Slot firmware 2.1.4: volume on the cabinet

- **VOLUME + / − buttons:** wire a button from **GP12** to GND (louder) and one from **GP13** to GND (quieter). Each press
  moves the volume one step (0-10) and clicks so you can hear the level.
- **Volume knob (optional):** a 10k-50k pot with its ends on 3V3 and GND and the middle pin on **GP26, GP27 or GP28**. Pick
  that pin for *Volume knob* on the Calibration tab's pinout and tap Apply pins. The knob only changes the volume when
  you turn it, so the app and buttons still work.
- **No more beep-beep-beep:** the error beep (lever pulled with no bet) now plays at most once every 3 seconds, so a
  noisy button wire can't make it chatter.
- **Attract jingle switch:** the cabinet plays a short jingle by itself every 2 minutes while idle. The Cabinet sound card
  now has a button to turn that off.
- If the slot program ever stops with an error, the sound now shuts off, instead of looping the last bit of sound.
- Save to Pico Flash keeps the volume after a power cycle. Tap **Install controller** so the Pico gets firmware 2.1.4.

## Slot firmware 2.1.3: cleaner cabinet sound

- Less hiss: the Pico now plays the clips at 16 kHz, smoothing between the 8 kHz samples, instead of holding each
  sample in a "staircase" that came out as fuzz and crackle.
- The sound carrier now starts at **122 kHz**, which sounded clearest on the cabinet with the RC filter (GP14 → ~600 Ω
  → amp L, 22 nF L → G). The other carriers are still on the Cabinet sound card.
- Less hiss from parts: two more 22 nF caps from L to G (three in parallel) cut the remaining fuzz further, and a
  470 µF cap across the amp's 12 V input calms noise from the boost module.
- Tap **Install controller** after updating so the Pico gets firmware 2.1.3.

## Python mode

- **🐍 Python mode** in the serial console (Diagnostics tab): stops the slot program and gives you the Pico's
  MicroPython `>>>` prompt right in the app. Type Python and tap Send (Ctrl-C button to break out of a loop),
  then **Back to slot program** restarts it. Handy for quick checks like `import os; os.listdir()`.

## Slot firmware 2.1.2: sound actually comes out

- 2.1.1 reported `AUDIO=OK` and accepted every Play, but the speaker stayed silent: the Pico's PWM sound pin was
  never switched on (newer MicroPython only starts a PWM slice once a duty value is set). 2.1.2 enables it directly.
- New `SND:DIAG` console command prints the PWM and DMA state if sound is still missing.
- Tap **Install controller** after updating so the Pico gets firmware 2.1.2.
- Wiring that stopped the squeal: GP14 → ~600 Ω → amp L input, 22 nF capacitor from L to G, Pico GND → G.

## Slot firmware 2.1.1: fixes the squeal

- 2.1.0 squealed through the cabinet amp: its 122 kHz sound carrier beat against the class-D amp's own ~300 kHz
  clock. The carrier is now **488 kHz**, and the sound pin sits at **0 V with no carrier** whenever nothing has
  played for 8 s (it eases in and out, no thump).
- **Volume starts at 2 of 10** (a volume saved by 2.1.0 is capped to 2 once).
- New **Carrier** buttons on the Cabinet sound card (488 / 244 / 122 kHz) in case another one is quieter on your amp.
- Tap **Install controller** after updating so the Pico gets firmware 2.1.1.

## Slot firmware 2.1.0: cabinet sound

- **Sound effects from the cabinet speaker.** The Pico plays 20 clips (reel start, ticks, each reel stop, near miss,
  win, bonus fanfare, jackpot siren, coins, payout, error, attract jingle) from its own flash out of **GP14** into the
  cabinet amp. The phone plays nothing.
- **Cabinet sound card** on Bench & Play: sound on/off, volume 0-10 and a test player for every clip. On/off and
  volume are kept by **Save to Pico Flash**.
- **Install controller** now also copies `sound.py` and the `sfx/` clips. The first install takes a minute or two;
  later installs skip clips that are already there.
- New pin **Sound out (AUD)** in the pin mapper (default GP14, must not share a PWM slice with a servo).

## Wiring the amp (stereo TPA3110-type board)

GP14 straight to the amp's L input, Pico GND to the middle (ground) input pin. The amp runs from a 12 V adapter on
VCC / GND. Speaker on L+ and L− only; never tie L− or R− to ground. Volume starts low (2 of 10) because the pin swings
the full 3.3 V; turn it up on the Cabinet sound card. Optional later: 4.7 kΩ in the GP14 wire with 1 kΩ + 10 nF from L
to ground for cleaner sound.

2.1.1 was checked in a desktop simulation; not yet heard on the cabinet.

## Install

1. Download the **.apk** below (under *Assets*) and open it. It installs over the old version.
2. Plug in the Pico, then on the **Diagnostics** tab tap **Install controller on the Pico** (slot firmware 2.1.5).
