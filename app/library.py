"""Server folders for the room computer and saving what it plays into the room's files.

Folders: administrators allow a folder from the computer itself (u+ /home/odil); whoever knows a path inside an
allowed folder plays it with u. System folders, the server's own data and everything that is not audio or video
stay closed whatever an administrator types.

Saving (dl): the song the computer plays (VK, Yandex Music, a server folder, a link, a web page) goes into the
room's files; such a file deletes itself after the time the administrators set (comp_file_ttl seconds, 0 = never)."""
import collections
import os
import re
import secrets
import shutil
import sys
import time

from media_services import AUDIO_EXT, ServiceError, Track

MAX_TRACKS = 5000
NOT_FOUND = "Bunday fayl yoki papka yo'q"
WIN = os.name == "nt"
BLOCK_POSIX = ["/etc", "/proc", "/sys", "/dev", "/boot", "/root", "/var/lib", "/run", "/bin", "/sbin", "/lib",
               "/lib64", "/usr", "/snap", "/var/log", "/var/cache", "/var/spool", "/tmp"]


def natural(s):
    """1, 2, 10 - not 1, 10, 2."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s)]


def is_media(name):
    return name.lower().endswith(AUDIO_EXT) and not name.startswith(".")


def real(p):
    return os.path.realpath(os.path.abspath(p))


def norm(p):
    """For comparing only (Windows ignores the case of letters); names keep their own case elsewhere."""
    return os.path.normcase(real(p))


def inside(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # another drive on Windows
        return False


def blocked_roots(data_dir):
    out = [norm(data_dir)]
    if WIN:
        win = os.environ.get("SystemRoot", r"C:\Windows")
        out += [norm(win), norm(os.environ.get("ProgramFiles", r"C:\Program Files")),
                norm(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
                norm(os.environ.get("ProgramData", r"C:\ProgramData"))]
    else:
        out += [norm(p) for p in BLOCK_POSIX]
    here = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    out.append(norm(here))  # the program itself
    return out


def clean_arg(arg):
    a = (arg or "").strip().strip('"').strip("'").strip()
    return a


def looks_like_path(arg):
    a = clean_arg(arg)
    return a.startswith("/") or a.startswith("\\\\") or bool(re.match(r"^[A-Za-z]:[\\/]", a)) or a.startswith("~/")


def safe_name(title, ext):
    if (title or "").lower().endswith(ext.lower()):
        title = title[:-len(ext)]
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", title or "").strip().strip(".") or "qo'shiq"
    return name[:150] + ext


class Library:
    looks_like_path = staticmethod(looks_like_path)

    def __init__(self, srv, data_dir, enabled):
        self.srv = srv
        self.db = srv.db
        self.data_dir = data_dir
        self.enabled = enabled
        self.block = blocked_roots(data_dir)
        self.fails = collections.defaultdict(collections.deque)  # person -> times of wrong paths
        self.wait = {}  # person -> until
        self.db.x("CREATE TABLE IF NOT EXISTS music_paths(path TEXT PRIMARY KEY, real TEXT, by TEXT, ts REAL)")
        self._roots = []
        self.reload()

    # ---------- allowed folders ----------
    def reload(self):
        """The list is read here, on the server's own thread; the player and the folder walks only read this copy."""
        self._roots = [dict(r) for r in self.db.q("SELECT * FROM music_paths ORDER BY ts")]

    def roots(self):
        return list(self._roots)

    def is_blocked(self, real):
        if os.path.dirname(real) == real:  # a whole disk: / or C:\
            return True
        return any(inside(real, b) or inside(b, real) for b in self.block)

    def allowed(self, real):
        if self.is_blocked(real):
            return False
        return any(inside(real, r["real"]) for r in self.roots())

    def check(self, arg):
        """Runs in a thread (the folder may be big): (reply, raw, real) - real is None when it cannot be added."""
        raw = os.path.expanduser(clean_arg(arg))
        if not looks_like_path(raw) and not os.path.isabs(raw):
            return "To'liq yo'lni yozing: u+ /home/odil", raw, None
        real = norm(raw)
        if self.is_blocked(real):
            return "Bu yo'lni qo'shib bo'lmaydi: tizim yoki server papkasi", raw, None
        if not os.path.exists(real):
            return "Bu papkani ochib bo'lmadi. Disk ulanganini tekshiring.", raw, None
        try:
            if os.path.isdir(real):
                os.listdir(real)
            else:
                open(real, "rb").close()
        except OSError:
            return "Server bu papkani o'qiy olmaydi. Server egasi uni o'qishga ruxsat berishi kerak.", raw, None
        return "Yo'l qo'shildi: %s, %d ta audio fayl" % (raw, self.count(real)), raw, real

    def add(self, raw, real, who):
        self.db.x("INSERT OR REPLACE INTO music_paths(path,real,by,ts) VALUES(?,?,?,?)", (raw, real, who, time.time()))
        self.reload()

    def remove(self, arg):
        raw = os.path.expanduser(clean_arg(arg))
        real = norm(raw) if raw else ""
        row = self.db.one("SELECT * FROM music_paths WHERE path=? OR real=?", (raw, real))
        if not row:
            return "Bunday yo'l ro'yxatda yo'q"
        self.db.x("DELETE FROM music_paths WHERE path=?", (row["path"],))
        self.reload()
        return "Yo'l olib tashlandi: %s" % row["path"]

    def count(self, real, limit=200000):
        if os.path.isfile(real):
            return int(is_media(os.path.basename(real)))
        n = 0
        for _, dirs, files in os.walk(real):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            n += sum(1 for f in files if is_media(f))
            if n >= limit:
                break
        return n

    # ---------- playing a path ----------
    def guess_ok(self, key):
        until = self.wait.get(key, 0)
        return time.time() >= until

    def guess_failed(self, key):
        q = self.fails[key]
        now = time.time()
        q.append(now)
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= 10:
            self.wait[key] = now + 300
            q.clear()

    def tracks(self, arg):
        """Tracks for a path (a file or a folder with its subfolders); ServiceError when it cannot be played.
        Returns (tracks, how many there were before the limit)."""
        raw = os.path.expanduser(clean_arg(arg))
        if not os.path.isabs(raw):
            raise ServiceError(NOT_FOUND)
        real = norm(raw)
        if not self.allowed(real) or not os.path.exists(real):
            raise ServiceError(NOT_FOUND)  # the same answer: nobody learns which folders exist
        if os.path.isfile(real):
            if not is_media(os.path.basename(real)):
                raise ServiceError(NOT_FOUND)
            return [self.track(os.path.realpath(raw))], 1
        out, total = [], 0
        for root, dirs, files in os.walk(os.path.realpath(raw)):
            dirs[:] = sorted((d for d in dirs if not d.startswith(".")), key=natural)  # own files first, then subfolders
            for f in sorted(files, key=natural):
                if not is_media(f):
                    continue
                p = os.path.realpath(os.path.join(root, f))
                if not self.allowed(norm(p)):  # a link leading out of the allowed folder
                    continue
                total += 1
                if len(out) < MAX_TRACKS:
                    out.append(self.track(p))
        if not out:
            raise ServiceError("Bu papkada audio fayl yo'q")
        return out, total

    @staticmethod
    def track(real):
        return Track(os.path.splitext(os.path.basename(real))[0], "path", url=real)

    def still_ok(self, real):
        """A song kept in favourites: its folder may have been taken off the list since."""
        return self.enabled and self.allowed(norm(real)) and os.path.isfile(real)

    # ---------- saving what is played into the room ----------
    def ttl(self):
        try:
            return max(0, int(self.srv.settings.get("comp_file_ttl", 300)))
        except (TypeError, ValueError):
            return 300

    def fetch(self, t, dest_dir):
        """Downloads a track into dest_dir (blocking, run in a thread): (path, extension). Raises ServiceError."""
        sv = self.srv.services
        if t.live:
            raise ServiceError("Bu jonli efir, uni saqlab bo'lmaydi")
        if t.service == "files":
            raise ServiceError("Bu fayl allaqachon xonada bor")
        if t.service == "path":
            if not self.still_ok(t.url):
                raise ServiceError(NOT_FOUND)
            ext = os.path.splitext(t.url)[1].lower()
            dst = os.path.join(dest_dir, "dl" + ext)
            shutil.copyfile(t.url, dst)
            return dst, ext
        if t.service == "page":
            return self.fetch_page(t.ref["url"], dest_dir)
        if t.service == "yam":
            sv.yam()  # the account is read here: without Plus only a 30 second piece exists
            if sv.warn.get("yam"):
                raise ServiceError("Yandeks Plus yo'q: to'liq qo'shiqni saqlab bo'lmaydi")
            url, headers, ext = sv.yam_link(t.ref["id"]), {}, ".mp3"
        elif t.service == "vk":
            url, headers = sv.resolve(t)
            ext = ".mp3"
        else:
            url, headers = sv.resolve(t)
            ext = os.path.splitext(url.split("?")[0])[1].lower()
            if ext not in AUDIO_EXT:
                ext = ".mp3"
        return self.download(url, headers, dest_dir, ext), ext

    def download(self, url, headers, dest_dir, ext):
        import requests
        dst = os.path.join(dest_dir, "dl" + ext)
        h = {"User-Agent": "Mozilla/5.0"}
        h.update(headers or {})
        with requests.get(url, headers=h, stream=True, timeout=30) as r:
            r.raise_for_status()
            if "text/html" in r.headers.get("Content-Type", ""):
                raise ServiceError("Bu havolada fayl yo'q")
            with open(dst, "wb") as fh:
                for chunk in r.iter_content(256 * 1024):
                    fh.write(chunk)
                    if self.srv.free_space() < 0:
                        raise ServiceError("Serverda joy qolmadi")
        return dst

    @staticmethod
    def fetch_page(url, dest_dir):
        import yt_dlp
        opts = {"quiet": True, "no_warnings": True, "format": "bestaudio/best", "noplaylist": True,
                "outtmpl": os.path.join(dest_dir, "dl.%(ext)s")}
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=True)
        ext = "." + (info.get("ext") or "m4a")
        return os.path.join(dest_dir, "dl" + ext), ext

    async def save(self, comp, t, s):
        """Runs in the background: the music goes on. Tells the person the result."""
        import asyncio
        srv = self.srv
        loop = asyncio.get_running_loop()
        tmp = os.path.join(self.data_dir, "tmp", "dl_" + secrets.token_hex(8))
        os.makedirs(tmp, exist_ok=True)
        try:
            if srv.free_space() <= 0:
                raise ServiceError("Serverda joy qolmadi")
            path, ext = await loop.run_in_executor(None, self.fetch, t, tmp)
            name = safe_name(t.title, ext)
            if not srv.room_row(comp.rid):
                return
            old = srv.db.one("SELECT id FROM files WHERE room=? AND name=? AND comp=1", (comp.rid, name))
            if old:  # the same song is there already: it simply stays longer
                srv.db.x("UPDATE files SET ts=? WHERE id=?", (time.time(), old["id"]))
                self.tell(s, "Xonada bor, yana %s turadi" % fmt_ttl(self.ttl()) if self.ttl() else "Xonada bor: %s" % name)
                return
            size = os.path.getsize(path)
            if size > srv.free_space() + size:
                raise ServiceError("Serverda joy qolmadi")
            fid = secrets.token_hex(12)
            shutil.move(path, srv.file_path(fid))
            srv.db.x("INSERT INTO files(id,room,name,size,uploader,uploader_id,ts,comp) VALUES(?,?,?,?,?,?,?,1)",
                     (fid, comp.rid, name, size, s.nick, s.uid, time.time()))
            srv.to_room(comp.rid, {"t": "file_added", "nick": s.nick, "name": name, "size": size})
            self.tell(s, "Xonaga saqlandi: %s, %s" % (name, srv.fmt_size(size)))
        except ServiceError as e:
            self.tell(s, str(e))
        except Exception as e:
            import logging
            logging.getLogger("shams").warning("saving into the room failed: %s", e)
            self.tell(s, "Saqlab bo'lmadi: internet yoki havola ishlamadi")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def tell(s, text):
        if not s.closed:
            s.send({"t": "comp_reply", "text": text})

    def expire(self):
        """Called by the reaper: files the computer saved go away when their time is up, never under somebody
        still downloading them or while the computer plays them."""
        ttl = self.ttl()
        if not ttl:
            return
        now = time.time()
        for r in self.db.q("SELECT * FROM files WHERE comp=1 AND ts<?", (now - ttl,)):
            path = self.srv.file_path(r["id"])
            if self.srv.reading.get(r["id"]):
                continue
            c = self.srv.computers.get(r["room"])
            if c and c.state != "stopped" and c.current and c.current.url == path:
                continue
            try:
                os.remove(path)
            except OSError:
                pass
            self.db.x("DELETE FROM files WHERE id=?", (r["id"],))
            self.srv.to_room(r["room"], {"t": "file_removed", "name": r["name"]})


def fmt_ttl(sec):
    sec = int(sec)
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    parts = []
    if h:
        parts.append("%d soat" % h)
    if m:
        parts.append("%d daqiqa" % m)
    if s or not parts:
        parts.append("%d soniya" % s)
    return " ".join(parts)
