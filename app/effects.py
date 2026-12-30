"""Sound effects for music: speed, record (vinyl), pitch, echo and halls.

Pure numpy, 48 kHz stereo float32, streaming: process() takes any number of frames and returns whatever is
ready (the stages hold a few hundredths of a second inside them). When the settings change, the old chain and
the new one run side by side for half a second and the sound crossfades from one to the other, so the music
never breaks.

The same file lives in server/effects.py (room computer) and client/shams/effects.py (my own broadcast):
keep the two copies identical."""
import math

import numpy as np

RATE = 48000

# key, Uzbek name, reverb time (s), pre-delay (s), brightness (Hz), early reflections, default mix
HALLS = [
    ("small", "kichik xona", 0.5, 0.006, 7000, 6, 30),
    ("studio", "studiya", 0.3, 0.003, 9000, 4, 20),
    ("concert", "konsert zali", 2.0, 0.022, 5000, 10, 30),
    ("cathedral", "sobor", 4.0, 0.04, 3500, 12, 35),
    ("bath", "hammom", 1.2, 0.004, 11000, 14, 30),
    ("stadium", "stadion", 3.0, 0.08, 4000, 6, 30),
    ("corridor", "koridor", 1.0, 0.01, 8000, 16, 30),
    ("cave", "g'or", 5.0, 0.05, 2000, 8, 35),
]
# key, Uzbek name, delay (s), repeats, fall per repeat, default mix
ECHOES = [
    ("near", "yaqin", 0.15, 2, 0.5, 40),
    ("mountain", "tog'", 0.6, 4, 0.6, 45),
    ("far", "uzoq", 1.0, 3, 0.55, 40),
]
HALL_KEYS = [h[0] for h in HALLS]
ECHO_KEYS = [e[0] for e in ECHOES]
DEFAULTS = {"hall": "", "hall_mix": 30, "echo": "", "echo_mix": 40, "pitch": 0, "formant": True, "vinyl": 0,
            "speed": 1.0}
XFADE = RATE // 2  # half a second from the old settings to the new ones


def clean(p):
    """Valid settings from anything (a room's saved JSON, a command, a dialog)."""
    out = dict(DEFAULTS)
    p = p if isinstance(p, dict) else {}
    if p.get("hall") in HALL_KEYS:
        out["hall"] = p["hall"]
    if p.get("echo") in ECHO_KEYS:
        out["echo"] = p["echo"]
    for k, lo, hi in (("hall_mix", 0, 100), ("echo_mix", 0, 100), ("pitch", -12, 12), ("vinyl", -12, 12)):
        try:
            out[k] = int(max(lo, min(hi, round(float(p.get(k, out[k]))))))
        except (TypeError, ValueError):
            pass
    try:
        out["speed"] = round(max(0.5, min(2.0, float(p.get("speed", 1.0)))), 2)
    except (TypeError, ValueError):
        pass
    out["formant"] = bool(p.get("formant", True))
    return out


def ratio(p):
    """How many seconds of the song pass in one second of sound."""
    return p["speed"] * 2 ** (p["vinyl"] / 12.0)


def is_off(p):
    return not p["hall"] and not p["echo"] and not p["pitch"] and not p["vinyl"] and abs(p["speed"] - 1) < 0.005


def describe(p):
    """Uzbek words for the settings, in pieces the client's catalogue knows ("zal: konsert zali, kuchi 30; ton +3")."""
    parts = []
    if p["hall"]:
        parts.append("zal: %s, kuchi %d" % (dict((h[0], h[1]) for h in HALLS)[p["hall"]], p["hall_mix"]))
    if p["echo"]:
        parts.append("aks-sado: %s, kuchi %d" % (dict((e[0], e[1]) for e in ECHOES)[p["echo"]], p["echo_mix"]))
    if p["pitch"]:
        parts.append("ton %s%s" % ("%+d" % p["pitch"], "" if p["formant"] else ", multfilm ovozi"))
    if p["vinyl"]:
        parts.append("plastinka %s" % ("%+d" % p["vinyl"]))
    if abs(p["speed"] - 1) >= 0.005:
        parts.append("tezlik %s" % ("%g" % p["speed"]))
    return "; ".join(parts) if parts else "effektlar o'chiq"


# ---------- hall: impulse responses and partitioned convolution ----------
_IR = {}
_PART = {}
BLOCK = 1024


def make_ir(key):
    """A stereo impulse response for one hall, made from shaped noise (the same every time)."""
    if key in _IR:
        return _IR[key]
    _, _, rt, pre, bright, n_early, _ = next(h for h in HALLS if h[0] == key)
    rng = np.random.default_rng(1000 + HALL_KEYS.index(key))
    n = int(RATE * min(6.0, rt * 1.2 + pre + 0.05))
    t = np.arange(n) / RATE
    ir = np.zeros((n, 2), dtype=np.float64)
    start = int(pre * RATE)
    tail = rng.standard_normal((n, 2))
    # high frequencies die away faster than low ones: two bands with their own decay
    spec = np.fft.rfft(tail, axis=0)
    f = np.fft.rfftfreq(n, 1.0 / RATE)[:, None]
    low = np.fft.irfft(spec / np.sqrt(1 + (f / bright) ** 2), n=n, axis=0)
    high = np.fft.irfft(spec * (f / bright) / np.sqrt(1 + (f / bright) ** 2), n=n, axis=0)
    env_lo = np.exp(-6.91 * np.maximum(0, t - pre) / rt)[:, None]
    env_hi = np.exp(-6.91 * np.maximum(0, t - pre) / (rt * 0.45))[:, None]
    fade_in = np.clip((t - pre) / 0.01, 0, 1)[:, None]
    ir += (low * env_lo + 0.35 * high * env_hi) * fade_in
    # early reflections: single strong taps, left and right apart
    for i in range(n_early):
        d = start + int(rng.uniform(0.002, 0.012 + rt * 0.02) * RATE * (1 + i * 0.6))
        if d < n:
            g = 2.5 * (0.85 ** i)
            ch = i % 2
            ir[d, ch] += g * rng.uniform(0.7, 1.0)
            ir[min(n - 1, d + int(RATE * 0.0007)), 1 - ch] += g * 0.6
    if key == "stadium":  # the far stand answers with a slap a quarter of a second later
        d = start + int(0.25 * RATE)
        ir[d:d + 400] += 0.6 * rng.standard_normal((min(400, n - d), 2)) * np.exp(-np.arange(min(400, n - d)) / 120)[:, None]
    ir /= np.sqrt((ir ** 2).sum(axis=0, keepdims=True)) + 1e-12  # the wet sound as loud as the dry one
    _IR[key] = ir.astype(np.float32)
    return _IR[key]


def _parts(key):
    if key not in _PART:
        ir = make_ir(key)
        p = -(-len(ir) // BLOCK)
        pad = np.zeros((p * BLOCK, 2), dtype=np.float32)
        pad[:len(ir)] = ir
        blocks = pad.reshape(p, BLOCK, 2)
        _PART[key] = np.fft.rfft(blocks, n=2 * BLOCK, axis=1).astype(np.complex64)  # (P, B+1, 2)
    return _PART[key]


class Hall:
    """Uniformly partitioned convolution (overlap-save): BLOCK samples in, BLOCK out."""

    def __init__(self, key, mix):
        self.H = _parts(key)
        self.P = len(self.H)
        self.fdl = np.zeros((2 * self.P, BLOCK + 1, 2), dtype=np.complex64)
        self.w = 0
        self.prev = np.zeros((BLOCK, 2), dtype=np.float32)
        self.inq = np.zeros((0, 2), dtype=np.float32)
        m = mix / 100.0
        self.dry, self.wet = 1.0 - 0.45 * m, m * 0.9

    def process(self, x):
        self.inq = np.concatenate([self.inq, x]) if len(self.inq) else x
        out = []
        while len(self.inq) >= BLOCK:
            cur, self.inq = self.inq[:BLOCK], self.inq[BLOCK:]
            X = np.fft.rfft(np.concatenate([self.prev, cur]), axis=0).astype(np.complex64)
            self.prev = cur
            self.w = (self.w - 1) % self.P
            self.fdl[self.w] = X
            self.fdl[self.w + self.P] = X
            Y = np.einsum("pkc,pkc->kc", self.fdl[self.w:self.w + self.P], self.H)
            y = np.fft.irfft(Y, n=2 * BLOCK, axis=0)[BLOCK:].astype(np.float32)
            out.append(cur * self.dry + y * self.wet)
        return np.concatenate(out) if out else np.zeros((0, 2), dtype=np.float32)


class Echo:
    """Separate repeats coming back, left and right in turn."""

    def __init__(self, key, mix):
        _, _, d, reps, fall, _ = next(e for e in ECHOES if e[0] == key)
        m = mix / 100.0
        self.taps = []
        for i in range(1, reps + 1):
            g = m * (fall ** (i - 1)) * 0.8
            pan = (1.0, 0.55) if i % 2 else (0.55, 1.0)
            self.taps.append((int(d * i * RATE), g * pan[0], g * pan[1]))
        self.maxd = max(t[0] for t in self.taps)
        self.hist = np.zeros((self.maxd, 2), dtype=np.float32)

    def process(self, x):
        n = len(x)
        if not n:
            return x
        ext = np.concatenate([self.hist, x])
        y = x.copy()
        h = self.maxd
        for d, gl, gr in self.taps:
            seg = ext[h - d:h - d + n]
            y[:, 0] += seg[:, 0] * gl
            y[:, 1] += seg[:, 1] * gr
        self.hist = ext[-self.maxd:]
        return y


# ---------- pitch: phase vocoder, with or without keeping the voice's colour (formants) ----------
class Pitch:
    N = 2048
    HOP = 512

    def __init__(self, semitones, formant):
        self.r = 2 ** (semitones / 12.0)
        self.formant = formant
        n, h = self.N, self.HOP
        self.win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float64)
        self.gain = h / np.sum(self.win ** 2)
        self.k = np.arange(n // 2 + 1)
        self.expect = 2 * np.pi * h / n * self.k
        self.inbuf = np.zeros((n, 2))
        self.fill = 0  # new samples waiting in the input buffer
        self.last_phase = np.zeros((n // 2 + 1, 2))
        self.sum_phase = np.zeros((n // 2 + 1, 2))
        self.acc = np.zeros((n, 2))
        self.pending = np.zeros((0, 2), dtype=np.float32)
        self.lifter = 40

    def _env(self, mag):
        c = np.fft.irfft(np.log(mag + 1e-9), axis=0)
        c[self.lifter:-self.lifter] = 0
        return np.exp(np.fft.rfft(c, axis=0).real)

    def _frame(self):
        n, h, r = self.N, self.HOP, self.r
        X = np.fft.rfft(self.inbuf * self.win[:, None], axis=0)
        mag, ph = np.abs(X), np.angle(X)
        d = ph - self.last_phase
        self.last_phase = ph
        d -= self.expect[:, None]
        d = d - 2 * np.pi * np.round(d / (2 * np.pi))
        freq = self.k[:, None] + d * n / (2 * np.pi * h)
        if self.formant:
            env = self._env(mag)
            mag = mag / env
        nb = n // 2 + 1
        tgt = np.round(self.k * r).astype(int)
        ok = tgt < nb
        smag = np.zeros((nb, 2))
        sfreq = np.zeros((nb, 2))
        for c in range(2):
            np.add.at(smag[:, c], tgt[ok], mag[ok, c])
            sfreq[tgt[ok], c] = freq[ok, c] * r
        if self.formant:
            smag *= env
        self.sum_phase += 2 * np.pi * h / n * sfreq
        y = np.fft.irfft(smag * np.exp(1j * self.sum_phase), n=n, axis=0) * self.win[:, None] * self.gain
        self.acc += y
        out = self.acc[:h].copy()
        self.acc = np.concatenate([self.acc[h:], np.zeros((h, 2))])
        return out

    def process(self, x):
        h = self.HOP
        self.pending = np.concatenate([self.pending, x]) if len(self.pending) else x
        out = []
        while len(self.pending) >= h:
            chunk, self.pending = self.pending[:h], self.pending[h:]
            self.inbuf = np.concatenate([self.inbuf[h:], chunk])
            out.append(self._frame())
        return np.concatenate(out).astype(np.float32) if out else np.zeros((0, 2), dtype=np.float32)


# ---------- speed without pitch: WSOLA ----------
class Tempo:
    N = 2048
    HS = 1024
    TOL = 512

    def __init__(self, speed):
        self.ha = self.HS * speed
        self.win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.N) / self.N)).astype(np.float32)[:, None]
        self.buf = np.zeros((self.TOL, 2), dtype=np.float32)  # input; buf[0] is input position self.off
        self.off = -self.TOL
        self.k = 0
        self.prev = None  # input position of the last chosen frame
        self.acc = np.zeros((self.N, 2), dtype=np.float32)

    def process(self, x):
        self.buf = np.concatenate([self.buf, x])
        out = []
        n, hs, tol = self.N, self.HS, self.TOL
        while True:
            want = int(self.k * self.ha)
            if want + tol + n - self.off > len(self.buf):
                break
            if self.prev is None:
                best = want
            else:
                tmpl = self.buf[self.prev + hs - self.off:self.prev + hs + n - self.off].mean(axis=1)
                lo = max(self.off, want - tol)
                region = self.buf[lo - self.off:want + tol + n - self.off].mean(axis=1)
                if len(region) < n or len(tmpl) < n:
                    best = want
                else:
                    m = len(region) - n + 1
                    size = 1 << int(math.ceil(math.log2(len(region) + n)))
                    corr = np.fft.irfft(np.fft.rfft(region, size) * np.conj(np.fft.rfft(tmpl, size)), size)[:m]
                    best = lo + int(np.argmax(corr))
            seg = self.buf[best - self.off:best - self.off + n]
            self.acc += seg * self.win
            out.append(self.acc[:hs].copy())
            self.acc = np.concatenate([self.acc[hs:], np.zeros((hs, 2), dtype=np.float32)])
            self.prev = best
            self.k += 1
            drop = min(self.prev, int(self.k * self.ha) - tol) - self.off
            if drop > 0:
                self.buf = self.buf[drop:]
                self.off += drop
        return np.concatenate(out) if out else np.zeros((0, 2), dtype=np.float32)


# ---------- record: pitch and speed together, a plain resampler ----------
class Vinyl:
    def __init__(self, semitones):
        self.r = 2 ** (semitones / 12.0)
        self.buf = np.zeros((3, 2), dtype=np.float32)
        self.pos = 1.0  # read position in self.buf (cubic needs one sample before)

    def process(self, x):
        self.buf = np.concatenate([self.buf, x])
        last = len(self.buf) - 3
        if self.pos > last:
            return np.zeros((0, 2), dtype=np.float32)
        cnt = int((last - self.pos) / self.r) + 1
        t = self.pos + np.arange(cnt) * self.r
        i = t.astype(int)
        f = (t - i)[:, None]
        p0, p1, p2, p3 = self.buf[i - 1], self.buf[i], self.buf[i + 1], self.buf[i + 2]
        y = p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)))
        self.pos = t[-1] + self.r
        keep = int(self.pos) - 1
        self.buf = self.buf[keep:]
        self.pos -= keep
        return y.astype(np.float32)


class Chain:
    def __init__(self, p):
        self.p = p
        self.stages = []
        if p["vinyl"]:
            self.stages.append(Vinyl(p["vinyl"]))
        if abs(p["speed"] - 1) >= 0.005:
            self.stages.append(Tempo(p["speed"]))
        if p["pitch"]:
            self.stages.append(Pitch(p["pitch"], p["formant"]))
        if p["echo"]:
            self.stages.append(Echo(p["echo"], p["echo_mix"]))
        if p["hall"]:
            self.stages.append(Hall(p["hall"], p["hall_mix"]))

    def process(self, x):
        for s in self.stages:
            x = s.process(x)
            if not len(x):
                break
        return x


class Effects:
    """The public part: set() the settings at any time, process() the music."""

    def __init__(self, p=None):
        self.p = clean(p)
        self.cur = Chain(self.p)
        self.old = None
        self.obuf = self.nbuf = None
        self.xpos = 0
        self.want = None

    @property
    def ratio(self):
        return ratio(self.p)

    @property
    def active(self):
        return not is_off(self.p) or self.old is not None or self.want is not None

    def set(self, p):
        """May be called from any thread: the change is taken over by the next process()."""
        self.want = clean(p)

    def _switch(self, p):
        if p == self.p:
            return
        self.old = self.cur
        self.cur = Chain(p)
        self.p = p
        self.obuf = np.zeros((0, 2), dtype=np.float32)
        self.nbuf = np.zeros((0, 2), dtype=np.float32)
        self.xpos = 0

    def process(self, x):
        x = np.asarray(x, dtype=np.float32).reshape(-1, 2)
        if self.want is not None:
            p, self.want = self.want, None
            self._switch(p)
        if self.old is None:
            return self.cur.process(x) if self.cur.stages else x
        self.obuf = np.concatenate([self.obuf, self.old.process(x) if self.old.stages else x])
        self.nbuf = np.concatenate([self.nbuf, self.cur.process(x) if self.cur.stages else x])
        n = len(self.nbuf)
        if not n:
            return self.nbuf
        a = self.obuf[:n]
        if len(a) < n:
            a = np.concatenate([a, np.zeros((n - len(a), 2), dtype=np.float32)])
        r = np.clip((self.xpos + np.arange(n)) / XFADE, 0, 1)[:, None].astype(np.float32)
        y = a * (1 - r) + self.nbuf * r
        self.obuf = self.obuf[n:]
        self.nbuf = self.nbuf[:0]
        self.xpos += n
        if self.xpos >= XFADE:
            self.old = None
        return y
