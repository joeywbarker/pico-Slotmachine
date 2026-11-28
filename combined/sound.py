# sound.py  -  cabinet sound effects for the one-Pico slot machine (MicroPython, RP2040 / RP2350)
#
# Plays the 8 kHz mono 16-bit WAV clips in sfx/ on the Pico's flash out of ONE GPIO as PWM audio
# (default GP14) into the cabinet amp's L input, Pico GND to the amp's input ground.
# Direct wire works: the 122 kHz carrier is far above hearing and the amp's input stage. Keep the
# volume low (default 3 of 10) because the pin swings the full 3.3 V. Better, when parts are at hand:
#   GP14 -- 4.7 kohm --+-----------> amp L input
#                      |      |
#                   1 kohm  10 nF          (~0.6 V line level, ~19 kHz low-pass)
#                      |      |
#   Pico GND ----------+------+----> amp input ground

# How it plays without stalling the game: the PWM runs at 122 kHz with 1024 levels, and one DMA
# channel, paced by a DMA timer at the clip's sample rate, copies levels from a 2 KB ring buffer
# into the PWM compare register. update() (called from the main loop) refills whichever half of the
# ring the DMA is not reading, 512 samples (64 ms) at a time, converted by a viper function.
# If the loop is ever late the DMA just replays the old half (a stutter), never random memory.

import time
import sys
import micropython
from machine import Pin, PWM, mem32
import rp2
import uctypes

SFX_DIR = "sfx/"
WRAP = 1023                  # PWM levels 0..1023 -> 125 MHz / 1024 = 122 kHz carrier
MID = 512                    # silence (the line sits at half of 3.3 V; the coupling cap removes it)
HALF = 512                   # samples per half of the ring buffer
RING_BYTES = HALF * 4        # two halves of 16-bit levels = 2048 bytes
RING_BITS = 11               # 2 ** 11 = 2048: the DMA read address wraps inside the ring
_RP2350 = "RP2350" in sys.implementation._machine
PWM_BASE = 0x400A8000 if _RP2350 else 0x40050000
DMA_TIMER0 = 0x50000000 + (0x440 if _RP2350 else 0x420)
TREQ_TIMER0 = 0x3B
# Volume 0-10 -> scale (256 = full scale). Roughly even steps to the ear.
VOL_SCALE = (0, 4, 8, 14, 22, 34, 50, 72, 105, 160, 256)
DEFAULT_VOLUME = 3


@micropython.viper
def _convert(src, dst, n: int, vol: int):
    """n signed 16-bit samples in src -> PWM levels in dst, scaled by vol/256."""
    s = ptr16(src)
    d = ptr16(dst)
    i = 0
    while i < n:
        v = int(s[i])
        if v & 0x8000:
            v -= 0x10000
        v = 512 + ((v * vol) >> 14)
        if v < 1:
            v = 1
        elif v > 1022:
            v = 1022
        d[i] = v
        i += 1


@micropython.viper
def _fill(dst, start: int, n: int, level: int):
    d = ptr16(dst)
    i = start
    end = start + n
    while i < end:
        d[i] = level
        i += 1


def _wav_open(path):
    """-> (file positioned at the samples, sample rate, sample count) for 16-bit mono PCM WAV."""
    f = open(path, "rb")
    try:
        h = f.read(12)
        if h[0:4] != b"RIFF" or h[8:12] != b"WAVE":
            raise ValueError("not a WAV")
        rate = None
        while True:
            c = f.read(8)
            if len(c) < 8:
                raise ValueError("no data chunk")
            cid, size = c[0:4], int.from_bytes(c[4:8], "little")
            if cid == b"fmt ":
                fmt = f.read(size)
                fmt_tag = int.from_bytes(fmt[0:2], "little")
                chans = int.from_bytes(fmt[2:4], "little")
                rate = int.from_bytes(fmt[4:8], "little")
                bits = int.from_bytes(fmt[14:16], "little")
                if fmt_tag != 1 or chans != 1 or bits != 16:
                    raise ValueError("needs 16-bit mono PCM")
            elif cid == b"data":
                if rate is None:
                    raise ValueError("no fmt chunk")
                return f, rate, size // 2
            else:
                f.seek(size + (size & 1), 1)
    except Exception:
        f.close()
        raise


class Sound:
    """Clips play by priority: a clip only interrupts one of the same or lower priority,
    so a reel tick never cuts off the jackpot siren. Up to three clips can be queued to follow;
    playing a clip straight away (not queued) drops the queue."""

    def __init__(self, pin, volume=DEFAULT_VOLUME, on=True, rate=8000):
        self.pin = pin
        self.volume = volume
        self.on = on
        self.rate = 0
        self.f = None               # current clip file
        self.left = 0               # samples still to play from it
        self.name = None
        self.prio = -1
        self.loop = False
        self.next = []              # up to 3 (name, prio, loop) to play after the current clip
        self.missing = set()
        self.scratch = bytearray(HALF * 2)
        raw = bytearray(RING_BYTES * 2)               # carve a 2 KB-aligned ring out of 4 KB
        off = (-uctypes.addressof(raw)) & (RING_BYTES - 1)
        self._raw = raw
        self.ring = memoryview(raw)[off:off + RING_BYTES]
        self.base = uctypes.addressof(self.ring)
        self.pwm = PWM(Pin(pin))
        self.pwm.freq(100_000)
        s = (pin >> 1) & 7                           # PWM slice of GP0-GP29
        sl = PWM_BASE + 0x14 * s
        mem32[sl + 0x04] = 1 << 4                    # DIV = 1.0
        mem32[sl + 0x10] = WRAP                      # TOP
        self.cc = sl + 0x0C
        # Ease the line up to MID (~30 ms) so power-up doesn't pop, then the ring holds silence.
        for lvl in range(0, MID + 1, 16):
            mem32[self.cc] = lvl | (lvl << 16)
            time.sleep_ms(1)
        _fill(self.ring, 0, HALF * 2, MID)
        self.dma = rp2.DMA()
        self._set_rate(rate)
        self.ctrl = self.dma.pack_ctrl(size=1, inc_read=True, inc_write=False, ring_size=RING_BITS,
                                       ring_sel=False, treq_sel=TREQ_TIMER0)
        self._start()
        self.fill_half = 0          # the half the next refill goes into

    def _set_rate(self, rate):
        if rate == self.rate:
            return
        y = (machine_freq() + rate // 2) // rate
        mem32[DMA_TIMER0] = (1 << 16) | min(0xFFFF, y)   # rate = sys_clk * 1 / y
        self.rate = rate

    def _start(self):
        self.dma.config(read=self.base, write=self.cc, count=0x7FFFFFFF, ctrl=self.ctrl, trigger=True)

    def _playing_half(self):
        return ((self.dma.read - self.base) & (RING_BYTES - 1)) // (HALF * 2)

    # ------------------------------------------------------------ public
    def play(self, name, prio=1, loop=False, queue=False):
        if not self.on or name in self.missing:
            return
        if self.f and self.left > 0:
            if queue:
                if len(self.next) < 3:
                    self.next.append((name, prio, loop))
                return
            if prio < self.prio:
                return
        self.next = []
        if not self._open(name, prio, loop):
            return
        # Start right away: overwrite the half the DMA reaches next.
        h = self._playing_half() ^ 1
        self._refill(h)
        self.fill_half = h ^ 1

    def stop_loop(self, name=None):
        """Ends a looping clip (e.g. the reel spin ticks) once its current pass is over."""
        if self.loop and (name is None or self.name == name):
            self.loop = False

    def silence(self):
        self._close()
        self.next = []

    def set_volume(self, v):
        self.volume = max(0, min(10, v))

    def set_on(self, on):
        self.on = on
        if not on:
            self.silence()

    def update(self):
        """Call often (at least every 60 ms): refills the half of the ring the DMA has left."""
        if not self.dma.active():                    # ~3 days of samples later: start over
            self._start()
        if self._playing_half() != self.fill_half:
            self._refill(self.fill_half)
            self.fill_half ^= 1

    def close(self):
        self._close()
        try:
            self.dma.active(0)
            self.dma.close()
        except Exception:
            pass
        self.pwm.deinit()
        Pin(self.pin, Pin.IN)

    # ------------------------------------------------------------ inside
    def _open(self, name, prio, loop):
        self._close()
        try:
            f, rate, n = _wav_open(SFX_DIR + name + ".wav")
        except Exception as e:
            print("SOUND: can't play %s (%s)" % (name, e))
            self.missing.add(name)
            return False
        self._set_rate(rate)
        self.f, self.left, self.name, self.prio, self.loop = f, n, name, prio, loop
        return True

    def _close(self):
        if self.f:
            self.f.close()
        self.f, self.left, self.name, self.prio, self.loop = None, 0, None, -1, False

    def _refill(self, half):
        dst = self.ring[half * HALF * 2:(half + 1) * HALF * 2]
        done = 0
        while done < HALF and self.f:
            want = min(HALF - done, self.left)
            got = self.f.readinto(memoryview(self.scratch)[:want * 2]) // 2 if want else 0
            if got:
                _convert(self.scratch, dst[done * 2:], got, VOL_SCALE[self.volume])
                done += got
                self.left -= got
            if self.left <= 0 or not got:
                if self.next:                              # queued clip first, it also ends a loop
                    opened = False
                    while self.next and not opened:
                        name, prio, loop = self.next.pop(0)
                        opened = self._open(name, prio, loop)
                    if not opened:
                        break
                elif self.loop and got:                    # loop: rewind to the first sample
                    if not self._open(self.name, self.prio, True):
                        break
                else:
                    self._close()
        if done < HALF:
            _fill(dst, done, HALF - done, MID)


def machine_freq():
    import machine
    return machine.freq()
