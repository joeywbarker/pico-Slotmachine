# sound.py  -  cabinet sound effects for the one-Pico slot machine (MicroPython, RP2040 / RP2350)
#
# Plays the 8-22 kHz mono 16-bit WAV clips in sfx/ on the Pico's flash out of ONE GPIO as PWM audio
# (default GP14) into the cabinet amp's L input, Pico GND to the amp's input ground.
# Direct wire: keep the volume low (default 2 of 10) because the pin swings the full 3.3 V. Better,
# when parts are at hand:
#   GP14 -- 4.7 kohm --+-----------> amp L input
#                      |      |
#                   1 kohm  10 nF          (~0.6 V line level, ~19 kHz low-pass)
#                      |      |
#   Pico GND ----------+------+----> amp input ground

# Carrier: with the RC filter in place (GP14 -> ~600 ohm -> amp L, 22 nF L to G) the 122 kHz carrier
# (10-bit, 1024 levels) sounded clearest on the cabinet, so it is the default. Without the filter a
# class-D amp (~300 kHz clock) can beat against it and whistle; 488 kHz (8-bit) avoids that. The line
# is held at 0 V (no carrier at all) whenever nothing has played for IDLE_HOLD_S. It ramps up to mid
# level over 64 ms before a sound and back down after, so there is no thump.
# SND:PWM:<8|9|10> picks 488 / 244 / 122 kHz live if one of the others sounds cleaner on your amp.
#
# How it plays without stalling the game: the PWM runs at the carrier rate, and one DMA
# channel, paced by a DMA timer at twice the clip's sample rate (16 kHz for the 8 kHz clips), copies
# levels from a 4 KB ring buffer into the PWM compare register. Every second level is the average of
# two neighbouring samples (linear interpolation), which takes most of the "staircase" hiss out of
# 8 kHz playback. update() (called from the main loop) refills whichever half of the ring the DMA is
# not reading, 1024 levels (64 ms) at a time, converted by a viper function.
# Stall-proof (2.2.3): two play channels (one per half) chain through two "cleaner" channels:
#   play half 0 -> wipe half 0 to rest level -> play half 1 -> wipe half 1 -> play half 0 ...
# A wipe is an unpaced memory copy (~8 us), so there is no gap. If the main loop is ever late (flash
# access, GC, USB), the DMA plays rest level (silence) instead of replaying the last 128 ms of sound.
# Before 2.2.3 one channel looped the whole ring, so a stalled loop turned one reel tick into
# "tick tick tick" every 128 ms (the echo heard on the cabinet).

import time
import sys
import micropython
from machine import Pin, PWM, mem32
import rp2
import uctypes

SFX_DIR = "sfx/"
DEFAULT_BITS = 10            # PWM resolution: 10 -> 122 kHz (clearest on the cabinet), 9 -> 244, 8 -> 488 kHz at 125 MHz
RAMP = 1024                  # output levels (64 ms) to bring the line between 0 V and mid level
IDLE_HOLD_S = 8              # keep the carrier at mid this long after the last sound, then switch it off
OVERSAMPLE = 2               # output levels per sample for 8-11 kHz clips (interpolated); 16 kHz+ clips play 1:1
HALF = 1024                  # output levels per half of the ring buffer (64 ms at 16 kHz)
RING_BYTES = HALF * 4        # two halves of 16-bit levels = 4096 bytes
HALF_BITS = 11               # 2 ** 11 = 2048 bytes: each DMA address wraps inside its own half
_RP2350 = "RP2350" in sys.implementation._machine
PWM_BASE = 0x400A8000 if _RP2350 else 0x40050000
DMA_TIMER0 = 0x50000000 + (0x440 if _RP2350 else 0x420)
TREQ_TIMER0 = 0x3B
TREQ_FORCE = 0x3F            # unpaced (memory to memory)
# Volume 0-10 -> scale (256 = full scale). Roughly even steps to the ear.
VOL_SCALE = (0, 4, 8, 14, 22, 34, 50, 72, 105, 160, 256)
DEFAULT_VOLUME = 2


@micropython.viper
def _convert(src, dst, n: int, vol: int, mid: int, shift: int, prev: int) -> int:
    """n signed 16-bit samples in src -> 2n PWM levels mid +- mid in dst, scaled by vol/256.
    Each sample is preceded by the average of it and the one before (prev for the first).
    Returns the last level, to carry into the next call."""
    s = ptr16(src)
    d = ptr16(dst)
    top = mid + mid - 2
    p = prev
    i = 0
    j = 0
    while i < n:
        v = int(s[i])
        if v & 0x8000:
            v -= 0x10000
        v = v * vol
        if v < 0:                     # shift the magnitude so the result never depends on signed >>
            v = mid - ((0 - v) >> shift)
        else:
            v = mid + (v >> shift)
        if v < 1:
            v = 1
        elif v > top:
            v = top
        d[j] = (p + v) >> 1
        d[j + 1] = v
        p = v
        j += 2
        i += 1
    return p


@micropython.viper
def _convert1(src, dst, n: int, vol: int, mid: int, shift: int, prev: int) -> int:
    """Like _convert but one level per sample, for clips at 16 kHz and up (no interpolation needed)."""
    s = ptr16(src)
    d = ptr16(dst)
    top = mid + mid - 2
    v = prev
    i = 0
    while i < n:
        v = int(s[i])
        if v & 0x8000:
            v -= 0x10000
        v = v * vol
        if v < 0:
            v = mid - ((0 - v) >> shift)
        else:
            v = mid + (v >> shift)
        if v < 1:
            v = 1
        elif v > top:
            v = top
        d[i] = v
        i += 1
    return v


@micropython.viper
def _ramp(dst, start: int, n: int, r0: int, step: int, mid: int):
    """Levels mid * r / RAMP for r = r0, r0 + step, ... (step +1 up, -1 down)."""
    d = ptr16(dst)
    k = 0
    r = r0
    while k < n:
        d[start + k] = (mid * r) >> 10
        r += step
        k += 1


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

    def __init__(self, pin, volume=DEFAULT_VOLUME, on=True, rate=8000, bits=DEFAULT_BITS):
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
        self.scratch = bytearray(HALF * 2)            # up to HALF samples (16 kHz+ clips: 1 level each)
        self.os = OVERSAMPLE
        raw = bytearray(RING_BYTES * 2)               # carve a 4 KB-aligned ring out of 8 KB
        off = (-uctypes.addressof(raw)) & (RING_BYTES - 1)
        self._raw = raw
        self.ring = memoryview(raw)[off:off + RING_BYTES]
        self.base = uctypes.addressof(self.ring)
        # duty_u16 too: newer MicroPython only starts a PWM slice once both freq and duty are set.
        self.pwm = PWM(Pin(pin), freq=100_000, duty_u16=0)
        s = (pin >> 1) & 7                           # PWM slice of GP0-GP29
        self.slice = PWM_BASE + 0x14 * s
        mem32[self.slice + 0x04] = 1 << 4            # DIV = 1.0
        self.cc = self.slice + 0x0C
        mem32[self.cc] = 0                           # line at 0 V: no carrier until a sound plays
        self.set_bits(bits)
        mem32[self.slice] = 1                        # CSR: EN, free-running, no phase-correct, no invert
        self.ramp = 0                                # 0 = line at 0 V ... RAMP = line at mid level
        self.idle = 0                                # silent levels since the last sound
        self.prev = 0                                # last level written, for interpolation
        _fill(self.ring, 0, HALF * 2, 0)
        self.rest = bytearray(4)                     # level the cleaners wipe a played half to
        self.rest_addr = uctypes.addressof(self.rest)
        self.play_ch = (rp2.DMA(), rp2.DMA())        # play half 0 / half 1 into the PWM compare register
        self.wipe_ch = (rp2.DMA(), rp2.DMA())        # wipe half 0 / half 1 once it has been played
        self._set_rate(rate)
        self._start()
        self.fill_half = 0          # the half the next refill goes into

    def _set_rate(self, rate):
        if rate == self.rate:
            return
        self.os = OVERSAMPLE if rate <= 11025 else 1    # 8 kHz -> 16 kHz out; 16 kHz -> 16 kHz; 22 kHz -> 22 kHz
        out = rate * self.os
        y = (machine_freq() + out // 2) // out
        mem32[DMA_TIMER0] = (1 << 16) | min(0xFFFF, y)   # output rate = sys_clk * 1 / y
        self.rate = rate

    def _set_rest(self, level):
        self.rest[0] = level & 0xFF
        self.rest[1] = (level >> 8) & 0xFF

    def _start(self):
        """play0 -> wipe0 -> play1 -> wipe1 -> play0 ... (each channel's ring keeps it inside its half)."""
        for ch in self.play_ch + self.wipe_ch:
            ch.active(0)
        p, w = self.play_ch, self.wipe_ch
        pcs = []
        for h in (0, 1):
            half = self.base + h * HALF * 2
            pc = p[h].pack_ctrl(size=1, inc_read=True, inc_write=False, ring_size=HALF_BITS,
                                ring_sel=False, treq_sel=TREQ_TIMER0, chain_to=w[h].channel)
            wc = w[h].pack_ctrl(size=1, inc_read=False, inc_write=True, ring_size=HALF_BITS,
                                ring_sel=True, treq_sel=TREQ_FORCE, chain_to=p[h ^ 1].channel)
            w[h].config(read=self.rest_addr, write=half, count=HALF, ctrl=wc, trigger=False)
            p[h].config(read=half, write=self.cc, count=HALF, ctrl=pc, trigger=False)
            pcs.append(pc)
        p[0].config(read=self.base, write=self.cc, count=HALF, ctrl=pcs[0], trigger=True)

    def _playing_half(self):
        """0 or 1, or None in the few microseconds a wipe runs between the two halves."""
        if self.play_ch[0].active():
            return 0
        if self.play_ch[1].active():
            return 1
        return None

    def _running(self):
        return any(ch.active() for ch in self.play_ch + self.wipe_ch)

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
        p = self._playing_half()
        while p is None and self._running():         # a wipe is running: wait it out (~8 us)
            p = self._playing_half()
        h = (p or 0) ^ 1
        self._refill(h)
        self.fill_half = h ^ 1

    def stop_loop(self, name=None):
        """Ends a looping clip (e.g. the reel spin ticks) once its current pass is over."""
        if self.loop and (name is None or self.name == name):
            self.loop = False

    def silence(self):
        self._close()
        self.next = []

    def set_bits(self, bits):
        """PWM resolution 8, 9 or 10 bits (488 / 244 / 122 kHz carrier at 125 MHz)."""
        self.bits = max(8, min(10, bits))
        self.mid = 1 << (self.bits - 1)
        self.shift = 24 - self.bits                  # 32767 * 256 >> shift = mid
        mem32[self.slice + 0x10] = (1 << self.bits) - 1   # TOP
        self.ramp = min(getattr(self, "ramp", 0), RAMP)

    def diag(self):
        """Raw register snapshot for SND:DIAG: PWM slice and DMA channel state."""
        sl = self.slice
        p0, p1 = self.play_ch
        before = p0.read + p1.read
        time.sleep_ms(20)                            # ~320 levels at 16 kHz: READ should move
        after = p0.read + p1.read
        return ("PWM_CSR=%d,DIV=0x%x,TOP=%d,CC=0x%x,CTR=%d,DMA_CH=%d/%d/%d/%d,ACTIVE=%d,READ_MOVED=%d,"
                "HALF=%s,TIMER0=0x%x,RAMP=%d,REST=%d,PLAYING=%s" % (
                    mem32[sl] & 0xFF, mem32[sl + 4] & 0xFFF, mem32[sl + 0x10] & 0xFFFF,
                    mem32[sl + 0x0C] & 0xFFFFFFFF, mem32[sl + 8] & 0xFFFF, p0.channel, p1.channel,
                    self.wipe_ch[0].channel, self.wipe_ch[1].channel, 1 if self._running() else 0,
                    1 if after != before else 0, self._playing_half(), mem32[DMA_TIMER0] & 0xFFFFFFFF,
                    self.ramp, self.rest[0] | (self.rest[1] << 8), self.name or "-"))

    def carrier_khz(self):
        return machine_freq() // (1 << self.bits) // 1000

    def set_volume(self, v):
        self.volume = max(0, min(10, v))

    def set_on(self, on):
        self.on = on
        if not on:
            self.silence()

    def update(self):
        """Call often (at least every 60 ms): refills the half of the ring the DMA has left."""
        p = self._playing_half()
        if p is None:
            if not self._running():                  # chain broken (should not happen): start over
                self._start()
            return
        if p != self.fill_half:
            self._refill(self.fill_half)
            self.fill_half ^= 1

    def close(self):
        self._close()
        for ch in self.play_ch + self.wipe_ch:
            try:
                ch.active(0)
                ch.close()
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
        while done < HALF and self.f and self.ramp < RAMP:      # bring the line up before a sound
            n = min(HALF - done, RAMP - self.ramp)
            _ramp(dst, done, n, self.ramp, 1, self.mid)
            self.ramp += n
            done += n
            self.prev = (self.mid * self.ramp) >> 10
        while done < HALF and self.f:
            self.idle = 0
            room = (HALF - done) // self.os
            if room == 0:
                break
            want = min(room, self.left)
            got = self.f.readinto(memoryview(self.scratch)[:want * 2]) // 2 if want else 0
            if got:
                conv = _convert if self.os == 2 else _convert1
                self.prev = conv(self.scratch, dst[done * 2:], got, VOL_SCALE[self.volume],
                                 self.mid, self.shift, self.prev)
                done += got * self.os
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
        hold = IDLE_HOLD_S * (self.rate or 8000) * self.os
        while done < HALF:                                     # nothing playing
            if self.ramp >= RAMP and self.idle < hold:         # stay at mid for a while
                n = min(HALF - done, hold - self.idle)
                _fill(dst, done, n, (self.mid * RAMP) >> 10)
                self.idle += n
                self.prev = self.mid
            elif self.ramp > 0:                                # then ease down to 0 V
                n = min(HALF - done, self.ramp)
                _ramp(dst, done, n, self.ramp, -1, self.mid)
                self.ramp -= n
                self.prev = (self.mid * self.ramp) >> 10
            else:                                              # 0 V: no carrier, no whistle
                n = HALF - done
                _fill(dst, done, n, 0)
            done += n
        # A half the loop doesn't refill in time is wiped to this: mid while a sound is up, else the ramp level.
        self._set_rest((self.mid * self.ramp) >> 10)


def machine_freq():
    import machine
    return machine.freq()
