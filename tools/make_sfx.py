#!/usr/bin/env python3
"""Synthesizes the built-in cabinet sounds into combined/sfx/ (mono 16-bit WAV).

    python3 tools/make_sfx.py [rate]      # default 22050 Hz (firmware 2.3.0 outputs 22.05 kHz)

The firmware can play any clip at any pitch, so the reel stops are one thud tuned up a step per reel,
and the coin tally is one short coin played rising (see sfx_tally in main.py).

Same names, lengths and roles as the original 8 kHz set (those had no source in the repo). Everything is
band-limited to 0.45 x rate, starts and ends at zero (no clicks), and is levelled to one loudness so no clip
is much louder than the rest. Needs numpy.
"""
import os
import sys
import wave

import numpy as np

RATE = int(sys.argv[1]) if len(sys.argv) > 1 else 22050
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "combined", "sfx")
rng = np.random.default_rng(7)          # fixed seed: the same files every run


def t(sec):
    return np.arange(int(sec * RATE)) / RATE


def env(n, a=0.002, d=0.0, s=1.0, r=0.01, sec=None):
    """ADSR over n samples (times in seconds)."""
    e = np.full(n, s, float)
    na, nd, nr = int(a * RATE), int(d * RATE), int(r * RATE)
    na = max(1, min(na, n)); e[:na] = np.linspace(0, 1, na)
    if nd:
        nd = min(nd, n - na); e[na:na + nd] = np.linspace(1, s, nd)
    nr = max(1, min(nr, n)); e[n - nr:] *= np.linspace(1, 0, nr)
    return e


def decay(n, tau):
    return np.exp(-np.arange(n) / (tau * RATE))


def tone(f, sec, wave_="sine"):
    x = t(sec); ph = 2 * np.pi * np.cumsum(np.broadcast_to(f, x.shape)) / RATE if np.ndim(f) else 2 * np.pi * f * x
    if wave_ == "sine":
        return np.sin(ph)
    # band-limited square/saw by summing harmonics below the limit
    f0 = np.max(f) if np.ndim(f) else f
    out = np.zeros_like(x)
    k = 1
    while k * f0 < 0.45 * RATE:
        if wave_ == "square" and k % 2:
            out += np.sin(k * ph) / k
        elif wave_ == "saw":
            out += np.sin(k * ph) / k * (-1) ** (k + 1)
        k += 1
    return out * (4 / np.pi if wave_ == "square" else 2 / np.pi)


def bell(f, sec, tau=0.3):
    """Inharmonic metallic partials (coins, chimes)."""
    n = int(sec * RATE); x = t(sec); y = np.zeros(n)
    for ratio, amp, td in ((1, 1, 1), (2.76, .5, .6), (5.4, .3, .35), (8.9, .15, .2)):
        if f * ratio < 0.45 * RATE:
            y += amp * np.sin(2 * np.pi * f * ratio * x) * decay(n, tau * td)
    return y * env(n, a=0.001, r=0.005)


def noise(sec):
    return rng.standard_normal(int(sec * RATE))


def band(x, lo, hi):
    """FFT band-pass (also enforces the 0.45 x rate limit)."""
    hi = min(hi, 0.45 * RATE)
    F = np.fft.rfft(x); fr = np.fft.rfftfreq(len(x), 1 / RATE)
    F[(fr < lo) | (fr > hi)] = 0
    return np.fft.irfft(F, len(x))


def thunk(f, sec, tau=0.05):
    """Mechanical knock: pitched body + click."""
    n = int(sec * RATE); x = t(sec)
    sweep = f * (1 + 0.6 * np.exp(-x / 0.01))
    body = np.sin(2 * np.pi * np.cumsum(sweep) / RATE) * decay(n, tau)
    click = band(noise(sec), 1500, 6000) * decay(n, 0.004) * 0.6
    return body + click


def at(total_sec, *parts):
    """Mix (start_sec, signal) parts into a buffer total_sec long."""
    y = np.zeros(int(total_sec * RATE))
    for start, s in parts:
        i = int(start * RATE); s = s[:max(0, len(y) - i)]
        y[i:i + len(s)] += s
    return y


def notes(seq, step, f_wave="square", gate=0.85, tau=None):
    """[(freq or 0), ...] played every `step` s."""
    parts = []
    for k, f in enumerate(seq):
        if not f:
            continue
        n = tone(f, step * gate, f_wave) * env(int(step * gate * RATE), a=0.004, r=0.02)
        if tau:
            n *= decay(len(n), tau)
        parts.append((k * step, n))
    return parts


C5, D5, E5, F5, G5, A5, B5 = 523.25, 587.33, 659.25, 698.46, 783.99, 880.0, 987.77
C6, E6, G6, C7 = 1046.5, 1318.5, 1568.0, 2093.0


def make():
    s = {}
    s["reel_tick"] = at(0.10, (0.0, thunk(1800, 0.08, 0.012) * 0.8))
    s["reel_tick2"] = at(0.12, (0.0, thunk(1200, 0.10, 0.015) * 0.8))
    s["button_click"] = at(0.12, (0.0, thunk(2400, 0.05, 0.006)), (0.045, thunk(1300, 0.06, 0.01) * 0.7))
    # the same thud, a whole tone higher for each reel (1 -> 2 -> 3)
    s["reel_stop_1"] = at(0.36, (0.0, thunk(440, 0.34, 0.08)))
    s["reel_stop_2"] = at(0.36, (0.0, thunk(440 * 2 ** (2 / 12), 0.34, 0.08)))
    s["reel_stop_3"] = at(0.36, (0.0, thunk(440 * 2 ** (4 / 12), 0.34, 0.08)))
    s["reels_stopped"] = at(0.60, (0.0, thunk(520, 0.3, 0.08)), (0.12, bell(784, 0.45, 0.25) * 0.6))
    # reel start: motor spin-up (rising saw) with ratchet ticks speeding up
    x = t(1.2); f = 120 + 500 * (x / 1.2) ** 0.7
    motor = band(tone(f, 1.2, "saw"), 80, 3000) * env(len(x), a=0.15, r=0.15) * 0.35
    ticks = [(sum(0.12 * 0.86 ** j for j in range(k)), thunk(1600, 0.05, 0.008) * 0.6) for k in range(14)]
    s["reel_start"] = at(1.2, (0.0, motor), *[p for p in ticks if p[0] < 1.15])
    # coins
    s["coin_clink2"] = at(0.20, (0.0, bell(2050, 0.19, 0.07)), (0.04, bell(2560, 0.15, 0.05) * 0.6))
    # coin tally: played over and over at rising pitch, so short and bright; ends on the ding
    s["tally_coin"] = at(0.085, (0.0, bell(1760, 0.08, 0.025)))
    s["tally_ding"] = at(0.70, (0.0, bell(1760, 0.68, 0.3)), (0.0, bell(2637, 0.6, 0.25) * 0.5))
    s["coin_drop"] = at(0.35, (0.0, thunk(700, 0.12, 0.03) * 0.7), (0.05, bell(3100, 0.28, 0.08) * 0.5),
                        (0.15, bell(2700, 0.18, 0.05) * 0.35))
    rattle = [(rng.uniform(0, 1.6), bell(rng.uniform(1900, 3300), 0.2, rng.uniform(0.03, 0.07)) * rng.uniform(.3, .8))
              for _ in range(38)]
    s["coin_rattle"] = at(1.8, *rattle)
    # feedback tones
    s["error_beep"] = at(0.20, (0.0, tone(1046.5, 0.09, "square") * env(int(0.09 * RATE), r=0.01) * 0.6),
                         (0.11, tone(784, 0.09, "square") * env(int(0.09 * RATE), r=0.01) * 0.6))
    s["loss_tone"] = at(1.4, *notes([E5, D5, C5, 0], 0.22, "square", tau=0.5),
                        (0.75, tone(392 * (1 - 0.25 * t(0.6) / 0.6), 0.6, "square")
                         * env(int(0.6 * RATE), a=0.01, r=0.2) * 0.8))
    s["near_miss"] = at(1.5, *notes([C5, E5, G5, 0, G5, 0], 0.13, "square", tau=0.3),
                        (0.8, tone(784 * (1 - 0.45 * t(0.65) / 0.65), 0.65, "square") * env(int(0.65 * RATE), a=0.01, r=0.25)))
    s["small_win"] = at(0.8, *notes([C6, E6, G6], 0.09, "square", tau=0.25),
                        (0.27, bell(C7 / 2, 0.5, 0.25) * 0.8))
    s["payout_chime"] = at(0.9, *[(k * 0.11, bell(f, 0.55, 0.22)) for k, f in enumerate([G5, C6, E6, G6])])
    shower = [(rng.uniform(0, 2.3), bell(rng.choice([2093, 2637, 3136, 3520]), 0.25, rng.uniform(0.05, 0.1)) * rng.uniform(.3, .7))
              for _ in range(60)]
    s["payout_shower"] = at(2.5, *shower)
    s["bonus_fanfare"] = at(2.8, *notes([G5, G5, G5, C6, 0, G5, C6, E6, G6, G6, G6, 0], 0.17, "square", gate=0.8, tau=0.6),
                            (2.0, (tone(C6, 0.8, "square") + tone(E6, 0.8, "square") * 0.6)
                             * env(int(0.8 * RATE), a=0.01, r=0.3) * 0.6))
    x = t(3.2)
    siren_f = 500 + 1100 * (0.5 - 0.5 * np.cos(2 * np.pi * x / 0.8))
    siren = tone(siren_f, 3.2, "square") * env(len(x), a=0.05, r=0.3) * 0.6
    bells = [(0.4 * k, bell(C7 if k % 2 else 1568, 0.35, 0.15) * 0.5) for k in range(8)]
    s["jackpot_siren"] = at(3.2, (0.0, siren), *bells)
    s["attract_loop"] = at(2.4, *notes([C6, E6, G6, E6, C6, E6, G6, C7 / 2 * 1.5, G6, E6, C6, 0], 0.2, "square", gate=0.6, tau=0.25))
    return s


def level(x):
    """Band-limit, remove DC, fade the edges, then match loudness (RMS -17 dBFS, peak at most -1.5 dBFS)."""
    x = band(x, 40, 0.45 * RATE)
    f = min(len(x) // 4, int(0.003 * RATE))
    if f:
        x[:f] *= np.linspace(0, 1, f); x[-f:] *= np.linspace(1, 0, f)
    rms = np.sqrt(np.mean(x ** 2)) or 1
    x *= 10 ** (-17 / 20) / rms
    pk = np.max(np.abs(x))
    if pk > 10 ** (-1.5 / 20):
        x *= 10 ** (-1.5 / 20) / pk
    return np.round(x * 32767).astype("<i2")


def main():
    os.makedirs(OUT, exist_ok=True)
    total = 0
    clips = make()
    for name, x in sorted(clips.items()):
        pcm = level(x)
        with wave.open(os.path.join(OUT, name + ".wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm.tobytes())
        total += 44 + pcm.size * 2
        print("%-16s %5.2f s" % (name, pcm.size / RATE))
    print("%d clips at %d Hz, %d KB" % (len(clips), RATE, total // 1024))


if __name__ == "__main__":
    main()
