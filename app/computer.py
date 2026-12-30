"""The room computer: a TeamTalk-mediabot-like player that lives in a room at its own coordinate.
People walk to it and type TTMediaBot commands (p, n, b, s, u, c, v, m, sf, sb, sp, sv, f, r, gl, h, a).
Decoding (FFmpeg through PyAV) and Opus encoding run in a worker thread; an asyncio task sends one
20 ms packet at a time to everyone in the room."""
import asyncio
import collections
import json
import logging
import queue
import random
import struct
import threading
import time

import numpy as np

from media_services import ALL_SERVICES, Track, NothingFound, ServiceError, SERVICE_TITLES
import effects as fxm

log = logging.getLogger("shams.computer")
RATE = 48000
FRAME = 960
CODEC_OPUS_STEREO = 2
ORDERS = {1: "boshidan oxiriga", 2: "oxiridan boshiga"}
MODES = {"st": "bitta qo'shiq", "rt": "bitta qo'shiqni takrorlash", "tl": "ro'yxat bo'yicha",
         "rtl": "ro'yxatni takrorlash", "rnd": "aralash"}
# effect commands in other words (Russian, English, Uzbek with or without the apostrophe)
ALIASES = {"зал": "zal", "hall": "zal", "reverb": "zal", "эхо": "eho", "echo": "eho", "exo": "eho", "тон": "ton",
           "pitch": "ton", "пластинка": "pl", "plastinka": "pl", "vinyl": "pl", "эффекты": "ef", "fx": "ef",
           "скорость": "sp", "tezlik": "sp", "speed": "sp", "yo'g'on": "yogon", "yog'on": "yogon", "yo`g`on": "yogon",
           "толще": "yogon", "thicker": "yogon", "тоньше": "ingichka", "thinner": "ingichka"}
# Russian keyboard layout typed instead of Latin: same physical keys
RU2EN = dict(zip("йцукенгшщзхъфывапролджэячсмитьбю", "qwertyuiop[]asdfghjkl;'zxcvbnm,."))
HELP = """Kompyuter buyruqlari (TeamTalk mediabotidagidek):
p so'z - qidirib, topilganlarni qo'yish; p - pauza yoki davom
u havola - istalgan havoladan qo'yish (VK, Yandeks Musiqa, radio, sayt sahifasi, to'g'ridan fayl)
u yo'l - server papkasidan fayl yoki butun papkani qo'yish (u /home/odil); u? yo'l - papkani aralash, tasodifiy qo'shiqdan
u+ yo'l - papkani qo'yishga ruxsat berish, u- yo'l - ruxsatni olish, u+ - ruxsat etilgan yo'llar (administratorlar)
dl - chalinayotgan qo'shiqni xona fayllariga saqlash; dl raqam - ro'yxatdagi qo'shiqni saqlash
o - tartib: o 1 boshidan oxiriga, o 2 oxiridan boshiga
sv - qidiruv xizmati: sv vk, sv yam (Yandeks Musiqa), sv files (xona fayllari)
s - to'xtatish
n - keyingi, b - oldingi
c raqam - ro'yxatdan tanlash (c 3); c - hozir nechanchisi
sf, sb - 5 soniya oldinga va orqaga (sf 30 - 30 soniya)
v - balandlik; v 40 - balandlikni 40 qilish (0 dan 100 gacha)
sp - tezlik, ohang o'zgarmaydi; sp 1.5 (0.5 dan 2 gacha)
zal - zal effekti: zal 1 dan zal 8 gacha (kichik xona, studiya, konsert zali, sobor, hammom, stadion, koridor, g'or), zal 0 - o'chirish, zal kuch 40
eho - aks-sado: eho 1 yaqin, eho 2 tog', eho 3 uzoq, eho 0 - o'chirish, eho kuch 50
ton - ovoz ohangi: ton +3 ingichka, ton -3 yo'g'on, ton 0 asl; ingichka va yo'g'on - bittaga o'zgartiradi; ton tabiiy yoki ton multfilm
pl - plastinka: ohang va tezlik birga, pl +2 yoki pl -3, pl 0 - o'chirish
ef - hamma effektlar holati; ef 0 - hammasini o'chirish
m - ijro rejimi: st bitta, rt bittasini takrorlash, tl ro'yxat, rtl ro'yxatni takrorlash, rnd aralash
f - sevimlilar: f+ qo'shish, f- raqam o'chirish, f raqam qo'yish, f ro'yxat
r - oxirgi qo'yilganlar; r raqam - qo'yish
gl - hozirgi qo'shiq havolasi
fl - xona fayllari ro'yxati (Ctrl+F dagi audio va video fayllar)
k - kolonkalar: k 1 2 5 - faqat shu kolonkalardan, k all - hamma kolonkadan, k 0 - kolonkasiz (to'g'ridan quloqqa)
l - qulflash yoki ochish (xona egasi va moderator: faqat ular boshqaradi)
a - kompyuter haqida; h - shu yordam"""


class HttpFile:
    """Seekable reader over HTTP Range requests: used when FFmpeg itself cannot open an https link
    (some Yandex Music servers), Python's requests can. The start and the end of the file are kept in
    memory, so FFmpeg's probing (it jumps to the end for tags and back) costs no extra requests."""
    HEAD_MAX = 1 << 20
    TAIL = 64 * 1024

    def __init__(self, url, headers=None):
        import requests
        self.s = requests.Session()
        self.s.headers.update(headers or {})
        self.s.headers.setdefault("User-Agent", "Mozilla/5.0")
        self.pos = 0
        self.resp = None
        r = self.s.get(url, stream=True, timeout=15)
        r.raise_for_status()
        self.url = r.url
        self.size = int(r.headers.get("Content-Length") or 0)
        self.ranges = r.headers.get("Accept-Ranges", "").lower() == "bytes" and self.size > 0
        self.resp, self.rpos = r, 0  # open response and where it currently is
        self.head = bytearray()
        self.tail = None

    def _open_at(self, pos):
        if self.resp is not None:
            self.resp.close()
        r = self.s.get(self.url, headers={"Range": "bytes=%d-" % pos}, stream=True, timeout=15)
        r.raise_for_status()
        self.resp, self.rpos = r, pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = 1 << 20
        if self.size and self.pos >= self.size:
            return b""
        if self.pos < len(self.head):
            out = bytes(self.head[self.pos:self.pos + n])
            self.pos += len(out)
            return out
        if self.size and self.ranges and self.pos >= self.size - self.TAIL:
            if self.tail is None:
                r = self.s.get(self.url, headers={"Range": "bytes=%d-" % (self.size - self.TAIL)}, timeout=15)
                self.tail = r.content
            off = self.pos - (self.size - len(self.tail))
            out = self.tail[off:off + n]
            self.pos += len(out)
            return out
        if self.rpos != self.pos:
            if not self.ranges:
                raise OSError("bu manzilda siljitib bo'lmaydi")
            self._open_at(self.pos)
        out = b""
        for attempt in range(4):
            try:
                out = self.resp.raw.read(n)
                break
            except Exception:
                if not self.ranges or attempt == 3:
                    raise
                time.sleep(0.5 * (attempt + 1))
                self._open_at(self.pos)  # the connection broke: continue from the same byte
        if self.rpos == len(self.head) and len(self.head) < self.HEAD_MAX:
            self.head += out
        self.rpos += len(out)
        self.pos += len(out)
        return out

    def seek(self, off, whence=0):
        if whence == 2:
            if not self.size:
                raise OSError("hajmi noma'lum")
            self.pos = self.size + off
        elif whence == 1:
            self.pos += off
        else:
            self.pos = off
        self.pos = max(0, self.pos)
        return self.pos

    def tell(self):
        return self.pos

    def seekable(self):
        return self.ranges

    def close(self):
        if self.resp is not None:
            self.resp.close()


FFMPEG_FAILED = set()  # hosts FFmpeg could not open: go straight to the Python reader next time


def open_media(av, url, headers, prefer_python=False):
    from urllib.parse import urlparse
    host = urlparse(url).hostname or ""
    if (prefer_python or host in FFMPEG_FAILED) and url.startswith(("http://", "https://")) and ".m3u8" not in url:
        f = HttpFile(url, headers)
        try:
            return av.open(f, timeout=15), f
        except Exception:
            f.close()
            raise
    if url.startswith(("http://", "https://")):
        allow = "http,https,tcp,tls,crypto,hls,applehttp,httpproxy"
    else:
        allow = "file"
    opts = {"protocol_whitelist": allow}
    if allow != "file":
        opts.update({"reconnect": "1", "reconnect_streamed": "1", "reconnect_delay_max": "5", "rw_timeout": "15000000"})
    if headers:
        opts["headers"] = "".join("%s: %s\r\n" % kv for kv in headers.items())
    try:
        return av.open(url, options=opts, timeout=15), None
    except Exception:
        if not url.startswith(("http://", "https://")) or ".m3u8" in url:
            raise
        FFMPEG_FAILED.add(host)
    f = HttpFile(url, headers)
    try:
        return av.open(f, timeout=15), f
    except Exception:
        f.close()
        raise


class Player(threading.Thread):
    """Decodes one track after another into Opus packets."""

    def __init__(self, comp):
        super().__init__(daemon=True)
        self.comp = comp
        self.cmds = queue.Queue()
        self.packets = queue.Queue(maxsize=60)  # up to 1.2 s decoded ahead: slow links never starve the room
        self.running = True
        self.done = False  # the whole song is already in the queue

    def run(self):
        import av
        while self.running:
            job = self.cmds.get()
            if job is None:
                break
            track, start, gen = job
            if gen != self.comp.generation:
                continue  # replaced by a newer command (seek, next...) before it began
            try:
                threading.Thread(target=self.play_safe, args=(av, track, start, gen), daemon=True).start()
            except RuntimeError as e:  # no free threads left: say it instead of a silent "playing"
                log.error("stream not opened: %s", e)
                self.comp.event("failed", (gen, track.title))

    def play_safe(self, av, track, start, gen):
        try:
            self.play(av, track, start, gen)
        except Exception as e:
            log.warning("playback failed %s: %s", track.title, str(e)[:120])
            if gen == self.comp.generation:
                self.comp.event("failed", (gen, track.title))

    def flush(self):
        while True:
            try:
                self.packets.get_nowait()
            except queue.Empty:
                break

    def play(self, av, track, start, gen):
        comp = self.comp
        url, headers = comp.srv.services.resolve(track)
        if gen != comp.generation or not self.running:
            return
        container, raw = open_media(av, url, headers, prefer_python=track.service == "yam")
        try:
            st = container.streams.audio[0]
            st.thread_type = "NONE"  # one decoder thread is enough for sound; FFmpeg would start one per core
            dur = float(container.duration) / 1e6 if container.duration else 0.0
            comp.duration = 0.0 if track.live else dur
            if start > 0 and not track.live:
                container.seek(int(start * 1e6), any_frame=False, backward=True)
            fx = fxm.Effects(comp.fx)
            fx_ver = comp.fx_ver
            rs = av.AudioResampler(format="flt", layout="stereo", rate=RATE)
            enc = None
            enc_rate = 0
            buf = np.zeros((0, 2), dtype=np.float32)
            pos = start
            gain = comp.volume / 100.0
            pts = 0
            comp.event("started", track)
            for frame in container.decode(st):
                if gen != comp.generation or not self.running:
                    return
                if start > 0 and frame.time is not None and frame.time < start - 0.05:
                    continue
                if fx_ver != comp.fx_ver:  # changed while playing: the effects crossfade, the song goes on
                    fx_ver = comp.fx_ver
                    fx.set(comp.fx)
                for r in rs.resample(frame):
                    a = r.to_ndarray().reshape(-1, 2)
                    buf = np.concatenate([buf, fx.process(a) if fx.active else a])
                while len(buf) >= FRAME:
                    if gen != comp.generation or not self.running:
                        return
                    while comp.paused and gen == comp.generation and self.running:
                        time.sleep(0.05)
                    chunk, buf = buf[:FRAME], buf[FRAME:]
                    target = comp.volume / 100.0
                    ramp = np.linspace(gain, target, FRAME, dtype=np.float32)[:, None]
                    gain = target
                    chunk = np.clip(chunk * ramp * ramp, -1, 1)  # squared: 50 sounds like TeamTalk's half volume
                    if enc is None or enc_rate != comp.rate:
                        enc_rate = comp.rate
                        enc = av.CodecContext.create("libopus", "w")
                        enc.sample_rate = RATE
                        enc.layout = "stereo"
                        enc.format = "flt"
                        enc.bit_rate = enc_rate
                        enc.options = {"application": "audio", "frame_duration": "20", "vbr": "on"}
                        enc.open()
                    af = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk.reshape(1, -1)), format="flt",
                                                    layout="stereo")
                    af.sample_rate = RATE
                    af.pts = pts
                    pts += FRAME
                    for pkt in enc.encode(af):
                        data = bytes(pkt)
                        while self.running and gen == comp.generation:
                            try:
                                self.packets.put(data, timeout=0.2)
                                break
                            except queue.Full:
                                continue
                    pos += FRAME / RATE * fx.ratio
                    if gen == comp.generation:
                        comp.position = pos
        finally:
            container.close()
            if raw is not None:
                raw.close()
        if gen == comp.generation:
            self.done = True
        while gen == comp.generation and self.running and not self.packets.empty():
            time.sleep(0.02)  # the end of the song is still on its way to the room
        if gen == comp.generation:
            comp.event("ended", gen)


class Computer:
    def __init__(self, srv, rid, sid):
        self.srv = srv
        self.rid = rid
        self.sid = sid
        self.tracks = []
        self.index = -1
        self.mode = "tl"
        self.volume = 50
        try:
            saved = json.loads(srv.room_row(rid)["comp_fx"] or "{}")
        except (ValueError, TypeError, KeyError, IndexError):
            saved = {}
        self.fx = fxm.clean(saved)  # kept in the room: a restart of the server does not lose it
        self.fx_ver = 0
        self.service = srv.services.available()[0]
        self.state = "stopped"  # stopped | playing | paused
        self.paused = False
        self.generation = 0
        self.fails = 0  # songs in a row that could not be opened
        self.position = 0.0
        self.duration = 0.0
        self.locked = False
        self.recents = collections.deque(maxlen=30)
        self.current = None
        self.seq = 0
        self.player = None
        self.task = None
        self.loop = asyncio.get_event_loop()
        self.rate = self.bitrate()  # read by the player thread (it must not touch SQLite)
        self.spk = "all"  # "all", [] (straight to the ears) or a list of speaker ids
        self.order = 1  # 1: from the first to the last, 2: from the last to the first
        self.bag = []  # shuffle: songs not played yet in this round
        self.hist = []  # shuffle: the songs played, for b

    @property
    def speed(self):
        return self.fx["speed"]

    def set_fx(self, **kw):
        new = fxm.clean(dict(self.fx, **kw))
        if new == self.fx:
            return False
        self.fx = new
        self.fx_ver += 1  # read by the player thread
        self.srv.db.x("UPDATE rooms SET comp_fx=? WHERE id=?", (json.dumps(new), self.rid))
        self.push_state()
        return True

    # ---------- place ----------
    def row(self):
        return self.srv.room_row(self.rid)

    def xy(self):
        r = self.row()
        if r["comp_x"] is not None and r["comp_x"] >= 0:
            return min(r["comp_x"], r["width"] - 1), min(r["comp_y"], r["height"] - 1)
        return r["width"] // 2, min(r["height"] - 1, r["height"] // 2 + 1)

    def pub(self):
        x, y = self.xy()
        return {"sid": self.sid, "nick": "Kompyuter", "guest": False, "admin": False, "account": "", "room": self.rid,
                "x": x, "y": y, "z": 0, "f": 0, "media": self.state != "stopped",
                "media_title": self.current.title if self.current else "", "media_spk": self.spk_ids(),
                "status": "online", "status_text": "",
                "mod": False, "deny": [], "recording": False, "bot": True}

    def spk_ids(self):
        return self.srv.clean_spk(self.row(), self.spk)

    def announce(self):
        if self.current and self.state != "stopped":
            self.srv.to_room(self.rid, {"t": "media", "sid": self.sid, "nick": "Kompyuter", "on": True,
                                        "title": self.current.title, "spk": self.spk_ids()})

    def bitrate(self):
        q = self.row()["quality"]
        try:
            return max(32000, min(320000, int(q.split("_")[1]) * 1000))
        except (IndexError, ValueError):
            return 320000 if q == "opus_max" else 128000

    # ---------- events from the player thread ----------
    def event(self, kind, data):
        self.loop.call_soon_threadsafe(self._event, kind, data)

    def _event(self, kind, data):
        if kind == "started":
            self.fails = 0
            self.current = data
            self.state = "paused" if self.paused else "playing"
            self.recents.appendleft(data)
            self.announce()
            self.push_state()
        elif kind == "ended":
            if self.state != "stopped" and data == self.generation:
                self.advance(auto=True)
        elif kind == "failed":
            gen, title = data
            if gen != self.generation or self.state == "stopped":
                return
            self.fails += 1
            self.say_room("Qo'yib bo'lmadi: %s" % title, "skip")
            if self.mode in ("rt", "st") or self.fails >= min(5, len(self.tracks)):
                self.fails = 0
                self.stop()
                self.say_room("Kompyuter to'xtadi: qo'shiqlarni ochib bo'lmayapti", "error")
            else:
                self.advance(auto=True)

    # ---------- playback ----------
    def ensure_player(self):
        if self.player is None or not self.player.is_alive():
            self.player = Player(self)
            self.player.start()
        if self.task is None or self.task.done():
            self.task = asyncio.ensure_future(self.sender())

    def start(self, index, at=0.0, track=None):
        """track: play this one whatever the list holds now (it may have been replaced meanwhile)."""
        if track is None:
            if not self.tracks:
                return
            self.index = index % len(self.tracks)
            track = self.tracks[self.index]
        self.generation += 1
        self.paused = False
        self.state = "playing"
        self.position = at
        self.duration = 0.0
        self.ensure_player()
        self.player.done = False
        self.player.flush()
        self.primed_at = None  # sending starts once a reserve is ready (see sender)
        self.start_t = self.loop.time()
        self.player.cmds.put((track, at, self.generation))
        self.current = track
        self.push_state()

    def stop(self, quiet=False):
        self.generation += 1
        self.state = "stopped"
        self.paused = False
        if self.player:
            self.player.flush()
        if self.current and not quiet:
            self.srv.to_room(self.rid, {"t": "media", "sid": self.sid, "nick": "Kompyuter", "on": False, "title": ""})
        self.current = None
        self.push_state()

    def first_index(self):
        """Where a new list starts: its first song, or its last one when the order is from the end."""
        self.bag, self.hist = [], []
        return 0 if self.order == 1 else max(0, len(self.tracks) - 1)

    def shuffle_next(self):
        """Every song once before any comes again; a new round never starts with the song just played."""
        n = len(self.tracks)
        if not self.bag:
            self.bag = [i for i in range(n) if i != self.index or n == 1]
            random.shuffle(self.bag)
        return self.bag.pop()

    def advance(self, auto=False, step=1):
        n = len(self.tracks)
        if not n:
            self.stop()
            return False
        if auto and self.mode == "st":
            self.stop()
            return False
        if auto and self.mode == "rt":
            self.start(self.index, track=self.current)
            return True
        if self.mode == "rnd":
            if step < 0:
                while self.hist and (self.hist[-1] == self.index or self.hist[-1] >= n):
                    self.hist.pop()
                if not self.hist:
                    return False
                self.start(self.hist.pop())
                return True
            if 0 <= self.index < n:
                self.hist = (self.hist + [self.index])[-200:]
            self.start(self.shuffle_next())
            return True
        if self.order == 2:
            step = -step  # from the last to the first: "next" goes up the list
        nxt = self.index + step
        if 0 <= nxt < n:
            self.start(nxt)
            return True
        if self.mode == "rtl" or (not auto):
            if self.mode == "rtl":
                self.start(nxt % n)
                return True
            return False
        self.stop()
        return False

    def seek(self, delta):
        if self.state == "stopped" or not self.current:
            return False
        if not self.current.live and not self.duration and self.loop.time() - getattr(self, "start_t", 0) < 20:
            return "wait"  # still opening, its length is not known yet
        if self.current.live or not self.duration:
            return None  # radio and other endless streams
        target = max(0.0, self.position + delta)
        if self.duration and target >= self.duration - 1:
            target = max(0.0, self.duration - 2)
        self.start(self.index, target, self.current)
        return target

    async def sender(self):
        """One packet every 20 ms to everyone in the room."""
        t = self.loop.time()
        while True:
            pl = self.player
            data = None
            if self.state == "playing" and pl is not None:
                if getattr(self, "primed_at", None) is None:
                    # wait for 0.3 s of music before the first packet, so a slow start never stutters
                    if pl.packets.qsize() >= 15 or pl.done or self.loop.time() - getattr(self, "start_t", 0) > 3:
                        self.primed_at = self.loop.time()
                else:
                    try:
                        data = pl.packets.get_nowait()
                    except queue.Empty:
                        data = None
                if data:
                    self.seq = (self.seq + 1) & 0xFFFF
                    inner = bytes([1]) + struct.pack(">H", self.seq) + bytes([CODEC_OPUS_STEREO]) + data
                    self.srv.send_room_audio(self.rid, struct.pack(">I", self.sid) + inner)
            t += 0.02
            d = t - self.loop.time()
            if d < -0.5:
                t = self.loop.time()
                d = 0.02
            await asyncio.sleep(max(0.0, d))

    def shutdown(self):
        self.generation += 1
        if self.player:
            self.player.running = False
            self.player.cmds.put(None)
        if self.task:
            self.task.cancel()

    # ---------- messages ----------
    def say_room(self, text, kind="play"):
        """kind tells the listeners' program how to treat it: "play" (someone put a song: a soft sound and a short
        line), "error" (the computer stopped: the same), "setting", "control" and "skip" (quiet). An older program
        does not know the kind and treats every event as before."""
        self.srv.to_room(self.rid, {"t": "comp_event", "sid": self.sid, "text": text, "kind": kind})

    def push_state(self):
        self.srv.to_room(self.rid, {"t": "comp_state", **self.state_obj()})

    def state_obj(self):
        x, y = self.xy()
        return {"sid": self.sid, "x": x, "y": y, "state": self.state, "title": self.current.title if self.current else "",
                "index": self.index, "tracks": [t.title for t in self.tracks[:300]], "count": len(self.tracks),
                "mode": self.mode, "volume": self.volume, "speed": self.speed, "service": self.service,
                "fx": self.fx, "fx_text": fxm.describe(self.fx),
                "services": self.srv.services.available(), "locked": self.locked,
                "services_off": {k: self.srv.services.problem(k) for k in ALL_SERVICES if self.srv.services.problem(k)},
                "position": int(self.position), "duration": int(self.duration), "order": self.order,
                "spk": self.spk_ids(), "speakers": self.srv.room_speakers(self.row())}


def parse(text):
    text = (text or "").strip()
    if not text:
        return "", ""
    word, _, arg = text.partition(" ")
    w = word.lower()
    w = ALIASES.get(w, w)
    if any(ch in RU2EN for ch in w):
        w = "".join(RU2EN.get(ch, ch) for ch in w)
    if w.startswith("f") and len(w) > 1 and w[1] in "+-":
        arg = (w[1:] + " " + arg).strip()
        w = "f"
    return w, arg.strip()


def clean_path(arg):
    return (arg or "").strip().strip('"').strip("'")[:300]


def fmt_time(sec):
    sec = int(sec)
    return "%d:%02d" % (sec // 60, sec % 60)


async def command(srv, comp, s, text):
    """Runs one TTMediaBot-style command typed by session s. Returns the reply text."""
    loop = asyncio.get_running_loop()
    w, arg = parse(text)
    who = s.nick
    if not w:
        return ""
    if w == "h":
        return HELP
    if w == "a":
        sv = ", ".join(SERVICE_TITLES.get(x, x) for x in srv.services.available())
        return ("Xona kompyuteri. Qidiruv: %s, shuningdek istalgan havola (u). Hozirgi xizmat: %s. Sifat %d kbit/s."
                % (sv, SERVICE_TITLES.get(comp.service, comp.service), comp.bitrate() // 1000))
    row = comp.row()
    if w == "l":
        if not srv.can_moderate(s, row):
            return "Qulflashni xona egasi va moderator qila oladi"
        comp.locked = not comp.locked
        comp.say_room("%s kompyuterni %s" % (who, "qulfladi: endi faqat egasi va moderatorlar boshqaradi" if comp.locked
                                              else "ochdi: hamma boshqara oladi"), "control")
        comp.push_state()
        return "Qulflandi" if comp.locked else "Ochildi"
    if w not in ("c", "v", "m", "sp", "gl", "r", "f", "sv", "k", "fl", "zal", "eho", "ton", "pl", "ef", "o", "u+") or arg:
        allowed = (row["comp_access"] or "all")
        if comp.locked or allowed == "mods":
            if not srv.can_moderate(s, row):
                return "Kompyuter qulflangan: uni faqat xona egasi va moderatorlar boshqaradi"
        elif allowed == "members" and (s.guest or not s.uid):
            return "Bu xonada kompyuterni ro'yxatdan o'tganlar boshqaradi"
    if w == "p":
        if not arg:
            if comp.state == "playing":
                comp.paused = True
                comp.state = "paused"
                comp.push_state()
                comp.say_room("%s pauza qildi" % who, "control")
                return "Pauza"
            if comp.state == "paused":
                comp.paused = False
                comp.state = "playing"
                comp.push_state()
                comp.say_room("%s davom ettirdi" % who, "control")
                return "Davom etmoqda: %s" % (comp.current.title if comp.current else "")
            if comp.tracks:
                comp.start(max(0, comp.index))
                return "Qo'yildi: %s" % comp.tracks[comp.index].title
            return "Hech narsa chalinmayapti. Qidirish uchun: p qo'shiq nomi"
        files = [dict(f, path=srv.file_path(f["id"])) for f in srv.room_files(comp.rid)] if comp.service == "files" else None
        try:
            tracks = await loop.run_in_executor(None, srv.services.search, comp.service, arg, files)
        except NothingFound:
            return "%s da topilmadi: %s" % (SERVICE_TITLES.get(comp.service, comp.service), arg)
        except ServiceError as e:
            return str(e)
        except Exception as e:
            log.warning("search failed: %s", e)
            return "Qidiruv ishlamadi, keyinroq urinib ko'ring"
        comp.tracks = tracks
        first = comp.first_index()
        comp.start(first)
        comp.say_room("%s kompyuterda qo'ydi: %s" % (who, tracks[first].title), "play")
        return "Topildi %d ta. Qo'yildi: %s. Boshqasini tanlash: c raqam" % (len(tracks), tracks[first].title)
    if w in ("u+", "u-"):
        lib = srv.library
        if not srv.can(s, "server_config"):
            return "Yo'l qo'shish faqat administratorlar uchun"
        if not lib.enabled:
            return "Bu serverda yo'l bilan qo'yish o'chiq"
        if w == "u+" and not arg:
            roots = lib.roots()
            return ("Ruxsat etilgan yo'llar: " + "; ".join(r["path"] for r in roots)) if roots else \
                "Ruxsat etilgan yo'l yo'q. Qo'shish: u+ /home/odil"
        if w == "u-":
            msg = lib.remove(arg)
            srv.alog(s, "music_path_remove", clean_path(arg))
            return msg
        msg, raw, real = await loop.run_in_executor(None, lib.check, arg)
        if real:
            lib.add(raw, real, s.login or s.nick)
            srv.alog(s, "music_path_add", raw)
        return msg
    if w in ("u", "u?") and arg and srv.library.looks_like_path(arg):
        lib = srv.library
        if not lib.enabled:
            return "Bu serverda yo'l bilan qo'yish o'chiq"
        who_may = srv.settings.get("music_access", "all")
        if who_may == "admins" and not s.admin:
            return "Server papkalaridan faqat administratorlar qo'ya oladi"
        if who_may == "members" and (s.guest or not s.uid):
            return "Server papkalaridan ro'yxatdan o'tganlar qo'ya oladi"
        key = (s.uid or 0, s.ip, s.nick)
        if not lib.guess_ok(key):
            return "Juda ko'p noto'g'ri yo'l. Keyinroq urinib ko'ring"
        try:
            tracks, total = await loop.run_in_executor(None, lib.tracks, arg)
        except ServiceError as e:
            if str(e) == "Bunday fayl yoki papka yo'q":
                lib.guess_failed(key)
            return str(e)
        comp.tracks = tracks
        if w == "u?":
            comp.mode = "rnd"
            comp.first_index()
            comp.index = -1
            first = comp.shuffle_next()
        else:
            first = comp.first_index()
        comp.start(first)
        comp.say_room("%s kompyuterda qo'ydi: %s" % (who, tracks[first].title), "play")
        title = tracks[first].title
        if total > len(tracks):
            msg = "Qo'yildi: %s (papkada %d ta, birinchi %d tasi qo'yildi)" % (title, total, len(tracks))
        elif len(tracks) > 1:
            msg = "Qo'yildi: %s (jami %d ta)" % (title, len(tracks))
        else:
            msg = "Qo'yildi: %s" % title
        return msg + (". Rejim: aralash" if w == "u?" else "")
    if w == "u?":
        return "Papka yo'lini yozing: u? /home/odil"
    if w == "o":
        if not arg:
            return "Tartib: %s. o 1 - boshidan oxiriga, o 2 - oxiridan boshiga" % ORDERS[comp.order]
        if arg.strip() not in ("1", "2"):
            return "o 1 - boshidan oxiriga, o 2 - oxiridan boshiga"
        comp.order = int(arg.strip())
        comp.push_state()
        return "Tartib: %s" % ORDERS[comp.order]
    if w == "dl":
        if arg:
            try:
                i = int(arg) - 1
                t = comp.tracks[i]
                if i < 0:
                    raise IndexError
            except (ValueError, IndexError):
                return "Ro'yxatda %d ta qo'shiq bor" % len(comp.tracks)
        else:
            t = comp.current if comp.state != "stopped" else None
            if not t:
                return "Hech narsa chalinmayapti. Ro'yxatdagisini saqlash: dl raqam"
        srv.spawn(srv.library.save(comp, t, s))
        return "Yuklanmoqda: %s" % t.title
    if w == "u":
        if not arg:
            return "Havolani yozing: u https://..."
        try:
            tracks = await loop.run_in_executor(None, srv.services.url_get, arg)
        except NothingFound:
            return "Bu havolada qo'shiq topilmadi"
        except ServiceError as e:
            return str(e)
        except Exception as e:
            log.warning("link failed: %s", e)
            return "Bu havolani ochib bo'lmadi"
        comp.tracks = tracks
        first = comp.first_index()
        comp.start(first)
        comp.say_room("%s kompyuterda havoladan qo'ydi: %s" % (who, tracks[first].title), "play")
        return "Qo'yildi: %s%s" % (tracks[first].title, " (jami %d ta)" % len(tracks) if len(tracks) > 1 else "")
    if w == "s":
        if comp.state == "stopped":
            if not comp.tracks:
                return "Hech narsa chalinmayapti"
            # the list ended by itself: s still takes its results off the screen
            comp.tracks, comp.index, comp.bag, comp.hist = [], -1, [], []
            comp.push_state()
            return "Ro'yxat tozalandi"
        # a stopped computer shows no old search results: the next song comes from a new search or link
        comp.tracks = []
        comp.index = -1
        comp.bag, comp.hist = [], []
        comp.stop()
        comp.say_room("%s to'xtatdi" % who, "control")
        return "To'xtatildi"
    if w in ("n", "b"):
        if comp.state == "stopped" and not comp.tracks:
            return "Hech narsa chalinmayapti"
        comp.fails = 0
        if comp.advance(step=1 if w == "n" else -1):
            return "Qo'yildi %d: %s" % (comp.index + 1, comp.tracks[comp.index].title)
        return "Keyingi qo'shiq yo'q" if w == "n" else "Oldingi qo'shiq yo'q"
    if w == "c":
        if not arg:
            if comp.state == "stopped":
                return "Hech narsa chalinmayapti"
            if comp.index < 0:
                return "Chalinmoqda: %s. Bu qo'shiq hozirgi ro'yxatda yo'q" % comp.current.title
            return "Chalinmoqda %d dan %d: %s" % (comp.index + 1, len(comp.tracks), comp.current.title)
        try:
            n = int(arg)
        except ValueError:
            return "Raqam yozing: c 3"
        if not comp.tracks:
            return "Ro'yxat bo'sh"
        i = n - 1 if n > 0 else len(comp.tracks) + n
        if not 0 <= i < len(comp.tracks):
            return "Ro'yxatda %d ta qo'shiq bor" % len(comp.tracks)
        comp.start(i)
        comp.say_room("%s kompyuterda tanladi: %s" % (who, comp.tracks[i].title), "play")
        return "Qo'yildi %d: %s" % (n, comp.tracks[i].title)
    if w in ("sf", "sb"):
        try:
            sec = float(arg) if arg else 5.0
        except ValueError:
            return "Soniyani raqam bilan yozing: sf 30"
        r = comp.seek(sec if w == "sf" else -sec)
        if r == "wait":
            return "Qo'shiq hali yuklanyapti, bir oz kuting"
        if r is None:
            return "Jonli efirni siljitib bo'lmaydi"
        if r is False:
            return "Hech narsa chalinmayapti"
        return "%s dan davom etadi" % fmt_time(r)
    if w == "v":
        if not arg:
            return "Balandlik %d" % comp.volume
        try:
            v = int(arg)
        except ValueError:
            return "0 dan 100 gacha raqam yozing: v 40"
        if not 0 <= v <= 100:
            return "0 dan 100 gacha raqam yozing"
        comp.volume = v
        comp.push_state()
        return "Balandlik %d" % v
    if w == "sp":
        if not arg:
            return "Tezlik %s" % ("%g" % comp.speed)
        try:
            v = float(arg.replace(",", "."))
        except ValueError:
            return "Tezlikni raqam bilan yozing: sp 1.5"
        if not 0.5 <= v <= 2.0:
            return "Tezlik 0.5 dan 2 gacha bo'ladi"
        if comp.set_fx(speed=v):
            comp.say_room("%s tezlikni o'zgartirdi: %s" % (who, "%g" % comp.speed), "setting")
        return "Tezlik %s" % ("%g" % comp.speed)
    if w == "m":
        if not arg:
            return "Rejim: %s. Rejimlar: %s" % (MODES[comp.mode], ", ".join("%s - %s" % kv for kv in MODES.items()))
        if arg.lower() not in MODES:
            return "Bunday rejim yo'q. Rejimlar: " + ", ".join(MODES)
        comp.mode = arg.lower()
        comp.push_state()
        return "Rejim: %s" % MODES[comp.mode]
    if w == "fl" or (w == "sv" and arg and arg.lower().split()[0] in ("files", "fayllar", "file")):
        if w == "sv":
            comp.service = "files"
        files = [dict(f, path=srv.file_path(f["id"])) for f in srv.room_files(comp.rid)]
        try:
            tracks = srv.services.search("files", "", files)
        except NothingFound:
            comp.push_state()
            return "Xonada audio yoki video fayl yo'q. Fayl yuklash: Shift+F5 (xona fayllari: Ctrl+F)"
        playing = comp.current if comp.state != "stopped" else None
        comp.tracks = tracks
        comp.index = next((i for i, t in enumerate(tracks) if playing and t.url == playing.url), -1)
        comp.push_state()
        return "Xona fayllari: %d ta. Qo'yish: ro'yxatda Enter yoki c raqam" % len(tracks)
    if w == "sv":
        sv = srv.services
        names = ", ".join("%s - %s" % (k, SERVICE_TITLES[k]) + (" (%s)" % sv.note(k) if sv.note(k) else "")
                          for k in ALL_SERVICES)
        if not arg:
            return "Qidiruv xizmati: %s. Bor xizmatlar: %s" % (SERVICE_TITLES.get(comp.service, comp.service), names)
        a = arg.lower().split()[0]
        a = {"yandex": "yam", "yandeks": "yam", "fayllar": "files", "file": "files"}.get(a, a)
        if a not in ALL_SERVICES:
            return "Noma'lum xizmat. Bor xizmatlar: " + names
        if sv.problem(a):
            return "%s\n%s o'chirilgan" % (sv.problem(a), a)  # the service chosen before stays
        comp.service = a
        comp.push_state()
        if sv.note(a):
            return "Qidiruv xizmati: %s. %s" % (SERVICE_TITLES[a], sv.note(a))
        return "Qidiruv xizmati: %s" % SERVICE_TITLES[a]
    if w == "k":
        spk = srv.room_speakers(row)
        names = ", ".join("%d %s" % (k["id"], k["name"]) for k in spk)
        if not arg:
            cur = comp.spk_ids()
            now = ("kolonkasiz, to'g'ridan quloqqa" if not cur else
                   "hamma kolonkalar" if len(cur) == len(spk) else ", ".join(str(i) for i in cur))
            return "Kolonkalar: %s. Hozir: %s. Tanlash: k 1 2 5, k all yoki k 0" % (names, now)
        a = arg.lower().replace(",", " ").split()
        if a[0] in ("all", "hammasi", "hamma"):
            comp.spk = "all"
        elif a[0] in ("0", "yoq", "yo'q", "off"):
            comp.spk = []
        else:
            try:
                ids = [int(x) for x in a]
            except ValueError:
                return "Kolonka raqamlarini yozing: k 1 2 5"
            chosen = srv.clean_spk(row, ids)
            if not chosen:
                return "Bunday kolonka yo'q. Kolonkalar: %s" % names
            comp.spk = chosen
        comp.announce()
        comp.push_state()
        cur = comp.spk_ids()
        return "Kompyuter %s chalmoqda" % ("kolonkasiz, to'g'ridan quloqqa" if not cur else
                                           "hamma kolonkalardan" if len(cur) == len(spk) else
                                           "kolonkalardan: " + ", ".join(str(i) for i in cur))
    if w == "gl":
        t = comp.current
        if not t:
            return "Hech narsa chalinmayapti"
        if t.service == "page":
            return t.ref["url"]
        if t.service == "yam":
            return "https://music.yandex.ru/track/%s" % t.ref["id"]
        if t.service == "files":
            return "Xona fayli: %s" % t.title
        if t.service == "path":
            return t.title  # a server file: its path is never told
        return t.url or t.title
    if w == "r":
        rec = list(comp.recents)
        if not rec:
            return "Hali hech narsa qo'yilmagan"
        if not arg:
            return "Oxirgi qo'yilganlar: " + "; ".join("%d %s" % (i + 1, t.title) for i, t in enumerate(rec[:15]))
        try:
            i = int(arg) - 1
            t = rec[i]
        except (ValueError, IndexError):
            return "Ro'yxatda %d ta" % len(rec)
        comp.tracks = rec
        comp.start(i)
        comp.say_room("%s kompyuterda qo'ydi: %s" % (who, t.title), "play")
        return "Qo'yildi: %s" % t.title
    if w == "f":
        if not s.uid:
            return "Sevimlilar faqat ro'yxatdan o'tganlar uchun"
        favs = srv.db.q("SELECT * FROM comp_favs WHERE uid=? ORDER BY id", (s.uid,))
        if not arg:
            if not favs:
                return "Sevimlilar bo'sh. Qo'shish: f+"
            return "Sevimlilar: " + "; ".join("%d %s" % (i + 1, r["title"]) for i, r in enumerate(favs[:30]))
        if arg.startswith("+"):
            t = comp.current
            if not t:
                return "Hech narsa chalinmayapti"
            import json as _j
            srv.db.x("INSERT INTO comp_favs(uid,title,service,ref,ts) VALUES(?,?,?,?,?)",
                     (s.uid, t.title, t.service, _j.dumps(t.to_json()), time.time()))
            return "Sevimlilarga qo'shildi: %s" % t.title
        if arg.startswith("-"):
            try:
                i = int(arg[1:].strip()) - 1
                r = favs[i]
            except (ValueError, IndexError):
                return "Qaysi raqamni o'chirish kerak: f- 2"
            srv.db.x("DELETE FROM comp_favs WHERE id=?", (r["id"],))
            return "O'chirildi: %s" % r["title"]
        try:
            i = int(arg) - 1
            r = favs[i]
        except (ValueError, IndexError):
            return "Sevimlilarda %d ta" % len(favs)
        import json as _j
        comp.tracks = [Track.from_json(_j.loads(x["ref"])) for x in favs]
        comp.start(i)
        comp.say_room("%s kompyuterda qo'ydi: %s" % (who, r["title"]), "play")
        return "Qo'yildi: %s" % r["title"]
    r = fx_command(comp, w, arg, who)
    if r is not None:
        return r
    return "Bunday buyruq yo'q. Yordam: h"


def _pick(arg, keys, names):
    """A number (1..n, 0 = off) or the start of a name."""
    a = arg.strip().lower()
    if a in ("0", "off", "yoq", "yo'q", "o'chir", "ochir"):
        return ""
    if a.isdigit():
        i = int(a)
        return keys[i - 1] if 1 <= i <= len(keys) else None
    for k, n in zip(keys, names):
        if k.startswith(a) or n.lower().replace("'", "").startswith(a.replace("'", "")):
            return k
    return None


def _num(a):
    try:
        return int(float(a.replace(",", ".").replace("+", "")))
    except ValueError:
        return None


def fx_command(comp, w, arg, who):
    """Effects: zal, eho, ton, ingichka, yogon, pl, ef (and fxset from the effects window). None: not one of them."""
    fx = comp.fx
    hall_names = [h[1] for h in fxm.HALLS]
    echo_names = [e[1] for e in fxm.ECHOES]
    changed = None
    if w == "fxset":
        try:
            p = json.loads(arg)
        except ValueError:
            return ""
        if comp.set_fx(**fxm.clean(p)):
            comp.say_room("%s effektlarni o'zgartirdi: %s" % (who, fxm.describe(comp.fx)), "setting")
        return ""
    if w == "zal":
        if not arg:
            cur = dict(zip(fxm.HALL_KEYS, hall_names)).get(fx["hall"])
            return ("Zal: %s. Turlar: %s, 0 - o'chirish. Kuchi: zal kuch 40" % (
                "%s, kuchi %d" % (cur, fx["hall_mix"]) if cur else "o'chiq",
                ", ".join("%d - %s" % (i + 1, n) for i, n in enumerate(hall_names))))
        a = arg.split()
        if a[0].lower() in ("kuch", "mix", "сила"):
            v = _num(a[1]) if len(a) > 1 else None
            if v is None or not 0 <= v <= 100:
                return "0 dan 100 gacha raqam yozing: zal kuch 40"
            changed = comp.set_fx(hall_mix=v)
        else:
            k = _pick(arg, fxm.HALL_KEYS, hall_names)
            if k is None:
                return "Bunday zal yo'q. Turlar: %s" % ", ".join("%d - %s" % (i + 1, n) for i, n in enumerate(hall_names))
            mix = next(h[6] for h in fxm.HALLS if h[0] == k) if k and k != fx["hall"] else fx["hall_mix"]
            changed = comp.set_fx(hall=k, hall_mix=mix)
    elif w == "eho":
        if not arg:
            cur = dict(zip(fxm.ECHO_KEYS, echo_names)).get(fx["echo"])
            return ("Aks-sado: %s. Turlar: %s, 0 - o'chirish. Kuchi: eho kuch 50" % (
                "%s, kuchi %d" % (cur, fx["echo_mix"]) if cur else "o'chiq",
                ", ".join("%d - %s" % (i + 1, n) for i, n in enumerate(echo_names))))
        a = arg.split()
        if a[0].lower() in ("kuch", "mix", "сила"):
            v = _num(a[1]) if len(a) > 1 else None
            if v is None or not 0 <= v <= 100:
                return "0 dan 100 gacha raqam yozing: eho kuch 50"
            changed = comp.set_fx(echo_mix=v)
        else:
            k = _pick(arg, fxm.ECHO_KEYS, echo_names)
            if k is None:
                return "Bunday aks-sado yo'q. Turlar: %s" % ", ".join("%d - %s" % (i + 1, n) for i, n in enumerate(echo_names))
            mix = next(e[5] for e in fxm.ECHOES if e[0] == k) if k and k != fx["echo"] else fx["echo_mix"]
            changed = comp.set_fx(echo=k, echo_mix=mix)
    elif w in ("ton", "ingichka", "yogon"):
        if w == "ton" and not arg:
            return "Ton %s, %s. Ingichka: ton +3, yo'g'on: ton -3, asl: ton 0" % (
                "%+d" % fx["pitch"], "tabiiy ovoz" if fx["formant"] else "multfilm ovozi")
        a = arg.lower()
        if w == "ton" and a in ("tabiiy", "natural", "естественный"):
            changed = comp.set_fx(formant=True)
        elif w == "ton" and a in ("multfilm", "cartoon", "мультфильм"):
            changed = comp.set_fx(formant=False)
        else:
            if w == "ton":
                v = _num(a)
            else:
                step = _num(a) if a else 1
                v = None if step is None else fx["pitch"] + (abs(step) if w == "ingichka" else -abs(step))
            if v is None or not -12 <= v <= 12:
                return "Ton -12 dan +12 gacha bo'ladi: ton +3"
            changed = comp.set_fx(pitch=v)
    elif w == "pl":
        if not arg:
            return "Plastinka %s. Ohang va tezlik birga: pl +2, pl -3, o'chirish: pl 0" % ("%+d" % fx["vinyl"])
        v = _num(arg)
        if v is None or not -12 <= v <= 12:
            return "Plastinka -12 dan +12 gacha bo'ladi: pl +2"
        changed = comp.set_fx(vinyl=v)
    elif w == "ef":
        if not arg:
            return "Effektlar: %s" % fxm.describe(fx)
        if arg.strip() in ("0", "off", "yoq", "yo'q"):
            changed = comp.set_fx(**fxm.DEFAULTS)
        else:
            return "Hamma effektlarni o'chirish: ef 0"
    else:
        return None
    if changed:
        comp.say_room("%s effektlarni o'zgartirdi: %s" % (who, fxm.describe(comp.fx)), "setting")
    return "Effektlar: %s" % fxm.describe(comp.fx)
