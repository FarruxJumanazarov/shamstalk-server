#!/usr/bin/env python3
"""Shams Talk server: TLS control channel + encrypted UDP voice relay."""
import asyncio
import base64
import collections
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import signal
import secrets
import shutil
import sqlite3
import ssl
import struct
import time

from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

import computer as comp_mod
import directory as dir_mod
import devpanel as dev_mod
import library as lib_mod
import srvconf
from media_services import Services

VERSION = "2.0.4"
SEEN_KEEP = 12 * 3600  # how long a room's files stay reachable for somebody who left it
KNOCK_TTL = 300  # a knock waits for the owner's answer 5 minutes, as long as the owner's window keeps it
PROTO = 2
CONF = srvconf.conf()
DATA = CONF.dir
HOST = CONF.get("host")
PORT = CONF.port
UDP_PORT = CONF.udp_port
DIRECTORY = CONF.flag("directory")  # only the official server keeps the list of open servers

MAX_FRAME = 256 * 1024
MIN_FREE = CONF.min_free  # uploads never take this; the official server keeps 10 GB for its other sites
WARN_FREE = MIN_FREE * 3 // 2
XCHUNK = 64 * 1024
PART_KEEP = 86400  # an interrupted upload can be continued for a day
BG_UNUSED = 10  # own background files not used by any room
BG_MAX = 15 * 1024 * 1024
CHUNK = 48 * 1024
MAX_CONN_PER_IP = 50  # a whole university sits behind one address
MAX_XFER_PER_IP = 40
MAX_CONN = 300
MAX_ROOMS_PER_USER = 3
MAIN_ROOM = 1
OLD_MAIN = ("Shams xonasi", "Asosiy umumiy xona")  # the name every server got before 2.0.3; the official one keeps it
MAX_DEPTH = 5  # rooms inside rooms

FLOORS = ["gilam", "parket", "yogoch", "kafel", "marmar", "linoleum", "beton",
          "otloq", "shagal", "qum", "qor", "metall"]
BG_LIB = ["yoq", "cafe", "opencafe", "dining_room", "office", "bighall", "smallhall",
          "room1", "room2", "park", "forest", "birds", "windandbirds", "windchimes",
          "rain1", "raininterior", "night", "city", "quietcity", "fireplace",
          "crowd1", "partycrowd", "bandroom"]
OPUS_LEVELS = [32, 48, 64, 96, 128, 160, 192, 256, 320]
QUALITIES = ["speex_nb", "speex_wb"] + ["opus_%d" % k for k in OPUS_LEVELS] + ["opus_16", "opus_max"]
DEFAULT_QUALITY = "opus_128"
MEDIA_POLICY = ["all", "owner", "none"]
STATUSES = ["online", "away", "busy", "question"]
DENY_KINDS = ["voice", "media", "text"]
RIGHTS = ["multi_login", "change_nick", "see_all", "create_room", "manage_rooms", "broadcast", "kick", "ban",
          "move_users", "make_mod", "upload", "download", "record", "voice", "media", "computer", "whisper", "pm",
          "server_config"]
USER_RIGHTS = ["change_nick", "see_all", "create_room", "upload", "download", "record", "voice", "media",
               "computer", "whisper", "pm"]
GUEST_RIGHTS = ["see_all", "download", "voice", "media", "computer", "whisper", "pm"]
SETTINGS = {"server_name": "Shams Talk", "motd": "", "max_users": 300, "user_timeout": 60, "reg_open": 1,
            "guest_allowed": 1, "max_rooms": MAX_ROOMS_PER_USER, "login_attempts": 10, "login_block_min": 10,
            "max_per_ip": MAX_CONN_PER_IP, "user_rights": USER_RIGHTS, "guest_rights": GUEST_RIGHTS,
            "flood_conn_on": 1, "flood_conn_count": 2, "flood_conn_win": 20, "flood_conn_wait": 30, "roof_on": 1,
            "listed": 0, "comp_file_ttl": 300, "music_access": "all", "maint": 0, "official_notices": []}
# a person on the roof is in no room: nobody hears them, they hear nobody, only these commands work there
ROOF_OK = {"move", "turn", "door", "goto", "roof", "knock", "knock_reply", "pm", "online", "rooms", "stats", "status",
           "route", "enter", "audio_tcp", "check_update", "change_nick", "change_pw", "move_user", "broadcast",
           "kick", "ban", "make_admin", "accounts", "bans", "unban", "admin_log", "admin_code_new", "settings_get",
           "settings_set", "disk", "echo", "dev", "fb", "dir_admin", "recording"} | {"acc_" + k for k in ("list", "get", "save", "delete", "ban", "unban")}
# message-of-the-day words in Uzbek, English and Russian: an admin writes them in his own language
MOTD_WORDS = {w: k for k, ws in {"nik": ("nik", "nick", "ник"), "onlayn": ("onlayn", "online", "онлайн"),
                                  "server": ("server", "сервер"), "sana": ("sana", "date", "дата"),
                                  "vaqt": ("vaqt", "time", "время")}.items() for w in ws}
MOTD_RX = re.compile("%(" + "|".join(sorted(MOTD_WORDS, key=len, reverse=True)) + ")%", re.I)
FLOOD_KINDS = {"chat", "pm", "broadcast", "whisper", "status", "change_nick", "knock", "kick", "ban", "op",
               "restrict", "media", "room_ban", "door_open"}
FLOOD_PRESETS = {"off": None, "10/10": (10, 10), "10/60": (10, 60), "60/60": (60, 60)}
FOREVER = 4102444800.0  # 2100-01-01
WALL_HEAR = 4  # squares from an open door where the room is heard through the wall
WALL_SRC = 14  # a sound further than this from the door does not pass through it

LOGIN_RE = re.compile(r"^[a-z0-9_а-яёўқғҳ]{3,20}$")
LATIN_RE = re.compile(r"[a-z]")
CYR_RE = re.compile(r"[а-яёўқғҳ]")
log = logging.getLogger("shams")


def vtuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def clean_text(s, maxlen):
    if not isinstance(s, str):
        return ""
    s = "".join(ch for ch in s if ch == "\n" or (ord(ch) >= 32 and ch != "\x7f"))
    return s.strip()[:maxlen]


def as_int(v, lo, hi, default):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def hash_pw(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + h.hex()


def check_pw(pw, stored):
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


class DB:
    def __init__(self, path):
        self.c = sqlite3.connect(path, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE, nick TEXT,
            pw TEXT, admin INTEGER DEFAULT 0, banned INTEGER DEFAULT 0, created REAL);
        CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY, name TEXT, descr TEXT, owner INTEGER,
            width INTEGER, height INTEGER, floor TEXT, bg_kind TEXT, bg_name TEXT, bg_file TEXT,
            bg_vol INTEGER, quality TEXT, pw TEXT, max_users INTEGER, media TEXT,
            door_x INTEGER, door_y INTEGER, created REAL);
        CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, room INTEGER, name TEXT, size INTEGER,
            uploader TEXT, uploader_id INTEGER, ts REAL);
        CREATE TABLE IF NOT EXISTS bgfiles(id TEXT PRIMARY KEY, owner INTEGER, size INTEGER, name TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS ipbans(ip TEXT PRIMARY KEY, until REAL);
        CREATE TABLE IF NOT EXISTS room_mods(room INTEGER, uid INTEGER, PRIMARY KEY(room, uid));
        CREATE TABLE IF NOT EXISTS room_bans(id INTEGER PRIMARY KEY, room INTEGER, uid INTEGER, ip TEXT,
            nick TEXT, by TEXT, ts REAL);
        """)
        if not self.c.execute("SELECT 1 FROM rooms WHERE id=?", (MAIN_ROOM,)).fetchone():
            self.c.execute("""INSERT INTO rooms(id,name,descr,owner,width,height,floor,bg_kind,bg_name,bg_file,
                bg_vol,quality,pw,max_users,media,door_x,door_y,created)
                VALUES(1,'Shams xonasi','Asosiy umumiy xona',0,20,20,'gilam','lib','cafe','',35,'opus_128','',200,'all',-1,-1,?)""",
                           (time.time(),))

        cols = {r[1] for r in self.c.execute("PRAGMA table_info(rooms)")}
        for col, typ in (("speakers", "TEXT DEFAULT ''"), ("comp_on", "INTEGER DEFAULT 1"), ("comp_x", "INTEGER DEFAULT -1"), ("comp_y", "INTEGER DEFAULT -1"),
                         ("comp_access", "TEXT DEFAULT 'all'"), ("comp_fx", "TEXT DEFAULT ''")):
            if col not in cols:
                self.c.execute("ALTER TABLE rooms ADD COLUMN %s %s" % (col, typ))
        ucols = {r[1] for r in self.c.execute("PRAGMA table_info(users)")}
        for col, typ in (("note", "TEXT DEFAULT ''"), ("disabled", "INTEGER DEFAULT 0"), ("rights", "TEXT"),
                         ("limits", "TEXT DEFAULT ''"), ("last_login", "REAL DEFAULT 0"),
                         ("default_room", "INTEGER DEFAULT 0"), ("ban_until", "REAL DEFAULT 0"),
                         ("ban_reason", "TEXT DEFAULT ''"), ("ban_by", "TEXT DEFAULT ''"), ("root", "INTEGER DEFAULT 0")):
            if col not in ucols:
                self.c.execute("ALTER TABLE users ADD COLUMN %s %s" % (col, typ))
        icols = {r[1] for r in self.c.execute("PRAGMA table_info(ipbans)")}
        for col, typ in (("reason", "TEXT DEFAULT ''"), ("by", "TEXT DEFAULT ''"), ("nick", "TEXT DEFAULT ''"),
                         ("ts", "REAL DEFAULT 0")):
            if col not in icols:
                self.c.execute("ALTER TABLE ipbans ADD COLUMN %s %s" % (col, typ))
        if "door_open" not in {r[1] for r in self.c.execute("PRAGMA table_info(rooms)")}:
            self.c.execute("ALTER TABLE rooms ADD COLUMN door_open INTEGER DEFAULT 0")
        if "parent" not in {r[1] for r in self.c.execute("PRAGMA table_info(rooms)")}:
            self.c.execute("ALTER TABLE rooms ADD COLUMN parent INTEGER DEFAULT 1")
            self.c.execute("UPDATE rooms SET parent=0 WHERE id=?", (MAIN_ROOM,))
        ucols = {r[1] for r in self.c.execute("PRAGMA table_info(users)")}
        for col, typ in (("last_room", "INTEGER DEFAULT 0"), ("last_x", "INTEGER DEFAULT -1"),
                         ("last_y", "INTEGER DEFAULT -1"), ("last_pw", "TEXT DEFAULT ''")):
            if col not in ucols:
                self.c.execute("ALTER TABLE users ADD COLUMN %s %s" % (col, typ))
        fcols = {r[1] for r in self.c.execute("PRAGMA table_info(files)")}
        if "comp" not in fcols:  # 2.0: files the room computer saved (dl) delete themselves
            self.c.execute("ALTER TABLE files ADD COLUMN comp INTEGER DEFAULT 0")
        self.c.execute("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT)")
        self.c.execute("""CREATE TABLE IF NOT EXISTS admin_log(id INTEGER PRIMARY KEY, ts REAL, who TEXT, action TEXT,
            target TEXT, details TEXT)""")
        if not self.c.execute("SELECT 1 FROM users WHERE root=1").fetchone():
            first = self.c.execute("SELECT MIN(id) FROM users WHERE admin=1").fetchone()[0]
            if first:
                self.c.execute("UPDATE users SET root=1 WHERE id=?", (first,))
        self.c.execute("""CREATE TABLE IF NOT EXISTS comp_favs(id INTEGER PRIMARY KEY, uid INTEGER, title TEXT,
            service TEXT, ref TEXT, ts REAL)""")
        if self.c.execute("PRAGMA user_version").fetchone()[0] < 2:
            # 1.4: every existing room moves to Opus 128 kbit/s
            self.c.execute("UPDATE rooms SET quality='opus_128'")
            self.c.execute("PRAGMA user_version=2")

    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.c.execute(sql, args).fetchone()

    def x(self, sql, args=()):
        return self.c.execute(sql, args)

    def new_id(self, table):
        """Ids are never given twice: bans and files of a deleted room must not pass to a new one."""
        k = "seq_" + table
        row = self.one("SELECT v FROM settings WHERE k=?", (k,))
        top = self.one("SELECT COALESCE(MAX(id),0) m FROM %s" % table)["m"]
        if row is None and table in ("users", "rooms"):
            col = "uid" if table == "users" else "room"
            for t in ("room_bans", "room_mods"):
                top = max(top, self.one("SELECT COALESCE(MAX(%s),0) m FROM %s" % (col, t))["m"])
        n = max(top, int(row["v"]) if row else 0) + 1
        self.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, str(n)))
        return n


class Session:
    def __init__(self, server, reader, writer, ip):
        self.srv = server
        self.r = reader
        self.w = writer
        self.ip = ip
        self.sid = server.next_sid()
        self.uid = None
        self.login = ""
        self.nick = ""
        self.guest = False
        self.admin = False
        self.authed = False
        self.room = None
        self.x = self.y = self.z = 0
        self.f = 0
        self.key = secrets.token_bytes(32)
        self.aead = ChaCha20Poly1305(self.key)
        self.udp_addr = None
        self.tcp_audio = False
        self.last_rx = time.time()
        self.move_tokens = 8.0
        self.last_move = time.time()
        self.is_xfer = False
        self.xtoken = ""
        self.chat_tokens = 5.0
        self.chat_t = time.time()
        self.cmd_tokens = 40.0
        self.cmd_t = time.time()
        self.audio_count = 0
        self.audio_t = time.time()
        self.seen = {0: collections.deque(maxlen=128), 1: collections.deque(maxlen=128)}
        self.uploads = {}
        self.media_on = False
        self.media_title = ""
        self.media_spk = []
        self.closed = False
        self.client_version = ""
        self.waiting_update = False
        self.menu_update = False  # new clients update from their start menu, before logging in
        self.place = {}
        self.connected_at = time.time()
        self.bytes_in = 0
        self.bytes_out = 0
        self.status = "online"
        self.status_text = ""
        self.whisper_to = None
        self.echo_voice = False  # my own voice comes back to me through the server
        self.echo_media = False  # my own broadcast comes back to me through the server
        self.hush = 0.0  # voice is dropped until this time (a whisper that lost its listener)
        self.hush_talk = False  # the hush lasts while the voice keeps coming, until 2 seconds of silence
        self.deny = set()
        self.mod = False
        self.recording = False
        self.rights = set()
        self.limits = {}
        self.flood = collections.deque(maxlen=128)
        self.ipban = None
        self.wall_known = {}
        self.root = False
        self.roof = False
        self.want_roof = False
        self.want_room = None  # (name, password) asked for before logging in

    def pub(self):
        return {"sid": self.sid, "nick": self.nick, "guest": self.guest, "admin": self.admin,
                "account": self.login, "room": self.room, "x": self.x, "y": self.y, "z": self.z,
                "f": self.f, "media": self.media_on, "media_title": self.media_title, "media_spk": self.media_spk,
                "status": self.status, "status_text": self.status_text, "mod": self.mod,
                "deny": sorted(self.deny), "recording": self.recording, "roof": self.roof}

    def send_frame(self, typ, payload):
        if self.closed:
            return
        tr = self.w.transport
        if tr.is_closing():
            return
        if typ == 2 and tr.get_write_buffer_size() > 512 * 1024:
            return
        if tr.get_write_buffer_size() > 24 * 1024 * 1024:
            self.close()
            return
        data = struct.pack(">IB", len(payload) + 1, typ) + payload
        self.bytes_out += len(data)
        self.w.write(data)

    def send(self, obj):
        self.send_frame(1, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode())

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.w.close()
            except Exception:
                pass


class UDP(asyncio.DatagramProtocol):
    def __init__(self, server):
        self.srv = server
        self.tr = None

    def connection_made(self, transport):
        self.tr = transport

    def datagram_received(self, data, addr):
        if len(data) < 1 + 4 + 12 + 16 or len(data) > 1500:
            return
        typ = data[0]
        sid = struct.unpack(">I", data[1:5])[0]
        s = self.srv.sessions.get(sid)
        if not s or not s.authed:
            return
        try:
            inner = s.aead.decrypt(data[5:17], data[17:], data[:5])
        except Exception:
            return
        s.bytes_in += len(data)
        if s.udp_addr != addr:
            s.udp_addr = addr
        s.last_rx = time.time()
        if typ == 1:
            nonce = secrets.token_bytes(12)
            hdr = bytes([2]) + b"\0\0\0\0"
            pkt = hdr + nonce + s.aead.encrypt(nonce, inner[:16], hdr)
            s.bytes_out += len(pkt)
            self.tr.sendto(pkt, addr)
        elif typ == 16:
            self.srv.relay_audio(s, inner)

    def send_audio(self, s, inner):
        nonce = secrets.token_bytes(12)
        hdr = bytes([17]) + b"\0\0\0\0"
        pkt = hdr + nonce + s.aead.encrypt(nonce, inner, hdr)
        s.bytes_out += len(pkt)
        self.tr.sendto(pkt, s.udp_addr)


class Server:
    def __init__(self):
        os.makedirs(DATA, exist_ok=True)
        for d in ("files", "bg", "tmp"):
            os.makedirs(os.path.join(DATA, d), exist_ok=True)
        for f in os.listdir(os.path.join(DATA, "tmp")):
            try:
                os.remove(os.path.join(DATA, "tmp", f))
            except OSError:
                pass
        self.db = DB(os.path.join(DATA, "shams.db"))
        self.sessions = {}
        self._sid = 0
        self.started = time.time()
        self.udp = None
        self.fail_ip = collections.defaultdict(list)
        self.conn_hist = {}   # (ip, login) -> times this account left the server
        self.conn_wait = {}   # (ip, login) -> (until, nick)
        self.flood_told = {}  # (ip, login) -> when the administrators were last told
        self.room_deny = collections.defaultdict(set)  # room id -> kinds denied to everyone except moderators
        self.services = Services(DATA)
        self.computers = {}  # room id -> computer.Computer
        self.deny_mem = {}  # (room, person) -> kinds denied there, kept when the person leaves and comes back
        self.fail_room = collections.defaultdict(list)
        self.parts = {}  # upload id -> unfinished upload (it can be continued)
        self.seen = {}  # person -> {room: last time inside}: files queued there still go there after leaving
        self.xtokens = {}  # transfer token -> session id
        self.disk_warned = 0.0
        self.tasks = set()
        sec = self.db.one("SELECT v FROM settings WHERE k='secret'")
        if sec is None:
            self.db.x("INSERT INTO settings(k,v) VALUES('secret',?)", (secrets.token_hex(32),))
            sec = self.db.one("SELECT v FROM settings WHERE k='secret'")
        self.secret = sec["v"].encode()
        self.settings = dict(SETTINGS)
        for r in self.db.q("SELECT k,v FROM settings"):
            if r["k"] in SETTINGS:
                try:
                    self.settings[r["k"]] = json.loads(r["v"])
                except ValueError:
                    pass
        self.served = 0
        self.peak = 0
        self.gone_in = 0
        self.gone_out = 0
        self.listed_state = ""
        self.notices_for_admins = list(self.settings.get("official_notices") or [])
        self.server_new = None  # a newer server version found in the signed list: {"version", "notes", "important"}
        self.directory = dir_mod.Directory(self, DATA) if DIRECTORY else None
        self.library = lib_mod.Library(self, DATA, CONF.flag("music_paths"))
        self.dev = dev_mod.Dev(self, DATA) if DIRECTORY else None  # the developer panel lives on the official server
        self.services.path_guard = self.library.still_ok
        self.reading = collections.Counter()  # file id -> downloads going on now (it is not deleted under them)
        self.name_main_room()
        self.ensure_admin_code()

    def name_main_room(self):
        """Once: a server opened before 2.0.3 got the main room "Shams xonasi"; it takes the server's own name,
        unless the owner had named it himself. The official server keeps its name."""
        if DIRECTORY or self.db.one("SELECT 1 FROM settings WHERE k='main_room_named'"):
            return
        row = self.room_row(MAIN_ROOM)
        if row and (row["name"], row["descr"]) == OLD_MAIN:
            name = clean_text(self.settings.get("server_name"), 40) or "Shams Talk"
            self.db.x("UPDATE rooms SET name=?, descr='' WHERE id=?", (name if len(name) >= 2 else "Shams Talk", MAIN_ROOM))
            log.info("main room named after the server: %s", name)
        self.db.x("INSERT OR REPLACE INTO settings(k,v) VALUES('main_room_named','1')")

    def main_left(self, why_old, why_new, *args):
        """Why someone is in the main room: the old sentence on the official server and where the room is still
        "Shams xonasi" (every client translates it), otherwise one that names the room as it is."""
        main = self.room_row(MAIN_ROOM)
        if not main or DIRECTORY or main["name"] == OLD_MAIN[0]:
            return why_old % args
        return why_new % (args + (main["name"],))

    def next_sid(self):
        self._sid += 1
        return self._sid

    def ensure_admin_code(self):
        p = os.path.join(DATA, "admin_code.txt")
        if self.db.one("SELECT 1 FROM users WHERE admin=1"):
            if os.path.exists(p):
                os.remove(p)
            return
        if not os.path.exists(p):
            with open(p, "w") as fh:
                fh.write(secrets.token_hex(5).upper() + "\n")
            os.chmod(p, 0o600)

    def admin_code(self):
        p = os.path.join(DATA, "admin_code.txt")
        if os.path.exists(p):
            return open(p).read().strip()
        return None

    # ---------- rooms ----------
    def room_row(self, rid):
        return self.db.one("SELECT * FROM rooms WHERE id=?", (rid,))

    def parent_of(self, row):
        return row["parent"] or MAIN_ROOM if row["id"] != MAIN_ROOM else 0

    def ancestors(self, row):
        """Outer rooms, the nearest first; the main room is the last one."""
        out = []
        while row is not None and row["id"] != MAIN_ROOM and len(out) < 50:
            row = self.room_row(self.parent_of(row)) or self.room_row(MAIN_ROOM)
            out.append(row)
        return out

    def descendants(self, rid):
        """Rooms inside rid, the deepest last."""
        out, todo = [], [rid]
        while todo:
            kids = [r["id"] for r in self.db.q("SELECT id FROM rooms WHERE parent=? AND id<>?", (todo.pop(0), MAIN_ROOM))]
            out += kids
            todo += kids
        return out

    def room_doors(self, row):
        doors = []
        if row["id"] != MAIN_ROOM:
            out = self.room_row(self.parent_of(row)) or self.room_row(MAIN_ROOM)
            doors.append({"x": row["width"] // 2, "y": 0, "to": out["id"], "name": out["name"], "pw": False,
                          "open": bool(row["door_open"]), "exit": True})
        for r in self.db.q("SELECT id,name,pw,door_x,door_y,door_open FROM rooms WHERE parent=? AND id<>?",
                           (row["id"], MAIN_ROOM)):
            doors.append({"x": r["door_x"], "y": r["door_y"], "to": r["id"], "name": r["name"],
                          "pw": bool(r["pw"]), "open": bool(r["door_open"])})
        return doors

    def arrival_point(self, row, from_room):
        if from_room and from_room != row["id"]:
            fr = self.room_row(from_room)
            while fr is not None and fr["id"] != MAIN_ROOM:
                if self.parent_of(fr) == row["id"]:
                    return fr["door_x"], fr["door_y"]
                fr = self.room_row(self.parent_of(fr))
        if row["id"] == MAIN_ROOM:
            return row["width"] // 2, row["height"] // 2
        return row["width"] // 2, 0

    def room_pub(self, row):
        owner = ""
        if row["owner"]:
            u = self.db.one("SELECT nick FROM users WHERE id=?", (row["owner"],))
            owner = u["nick"] if u else ""
        return {"id": row["id"], "name": row["name"], "descr": row["descr"], "owner_id": row["owner"],
                "owner": owner, "width": row["width"], "height": row["height"], "floor": row["floor"],
                "bg_kind": row["bg_kind"], "bg_name": row["bg_name"], "bg_file": row["bg_file"],
                "bg_vol": row["bg_vol"], "quality": row["quality"], "pw": bool(row["pw"]),
                "max_users": row["max_users"], "media": row["media"], "doors": self.room_doors(row),
                "count": len(self.members(row["id"])), "deny": sorted(self.room_deny.get(row["id"], ())),
                "computer": self.comp_info(row), "speakers": self.room_speakers(row),
                "door_open": bool(row["door_open"]), "parent": self.parent_of(row),
                "path": [a["name"] for a in reversed(self.ancestors(row))],
                "inner": len(self.descendants(row["id"])), "file_count": self.file_count(row["id"])}

    def file_count(self, rid):
        ids = [rid] + self.descendants(rid)
        return self.db.one("SELECT COUNT(*) c FROM files WHERE room IN (%s)" % ",".join("?" * len(ids)), ids)["c"]

    def members(self, rid):
        return [s for s in self.sessions.values() if s.authed and s.room == rid]

    def to_room(self, rid, obj, exclude=None):
        if rid is None:
            return  # people on the roof and those still logging in are in no room
        for s in self.members(rid):
            if s is not exclude:
                s.send(obj)

    def to_all(self, obj, exclude=None):
        for s in list(self.sessions.values()):
            if s.authed and s is not exclude:
                s.send(obj)

    def free_door_slot(self, row, w=None, h=None, used=None):
        """A free place on the wall of a room for the door of a new inner room."""
        w, h = w or row["width"], h or row["height"]
        if used is None:
            used = {(r["door_x"], r["door_y"]) for r in
                    self.db.q("SELECT door_x,door_y FROM rooms WHERE parent=? AND id<>?", (row["id"], MAIN_ROOM))}
        used = set(used)
        if row["id"] != MAIN_ROOM:
            used.add((w // 2, 0))  # its own exit
        slots = []
        for step in (3, 1):
            for x in range(2, w - 2, step):
                slots.append((x, h - 1))
            for y in range(h - 3, 1, -step):
                slots.append((0, y))
                slots.append((w - 1, y))
            for x in range(2, w - 2, step):
                slots.append((x, 0))
        for sl in slots:
            if sl not in used and sl != (w // 2, h // 2):
                return sl
        return None

    def refit_doors(self, row, w, h):
        """New door places after the room changed its size: {room id: (x, y)}, or None when they do not fit."""
        out, used, late = {}, set(), []
        exit_ = (w // 2, 0) if row["id"] != MAIN_ROOM else None
        for r in self.db.q("SELECT id,door_x,door_y FROM rooms WHERE parent=? AND id<>?", (row["id"], MAIN_ROOM)):
            x, y = r["door_x"], r["door_y"]
            if x == row["width"] - 1:
                x = w - 1
            if y == row["height"] - 1:
                y = h - 1
            x, y = min(x, w - 1), min(y, h - 1)
            if (x, y) in used or (x, y) == exit_ or not (x in (0, w - 1) or y in (0, h - 1)):
                late.append(r["id"])
                continue
            used.add((x, y))
            out[r["id"]] = (x, y)
        for rid in late:
            sl = self.free_door_slot(row, w, h, used)
            if sl is None:
                return None
            used.add(sl)
            out[rid] = sl
        return out

    def can_manage(self, s, row):
        return bool(s.admin or "manage_rooms" in s.rights or (s.uid and row["owner"] == s.uid))

    def is_owner(self, s, row):
        """The room's owner or an administrator (nobody else opens doors or builds inside a room)."""
        return bool(row) and bool(s.admin or (s.uid and row["owner"] == s.uid))

    def can_delete(self, s, row):
        return self.can_manage(s, row) or any(s.uid and a["owner"] == s.uid for a in self.ancestors(row))

    # ---------- speakers ----------
    @staticmethod
    def default_speakers(w, h):
        """Four corners and the centre. West side plays the left channel, east side the right."""
        return [{"id": 1, "name": "shimoli-g'arbiy", "x": 0, "y": h - 1, "ch": "L"},
                {"id": 2, "name": "shimoli-sharqiy", "x": w - 1, "y": h - 1, "ch": "R"},
                {"id": 3, "name": "janubi-g'arbiy", "x": 0, "y": 0, "ch": "L"},
                {"id": 4, "name": "janubi-sharqiy", "x": w - 1, "y": 0, "ch": "R"},
                {"id": 5, "name": "markaziy", "x": w // 2, "y": h // 2, "ch": "M"}]

    def room_speakers(self, row):
        """Only the speakers the owner moved are stored; the others follow the size of the room."""
        w, h = row["width"], row["height"]
        try:
            moved = {k["id"]: k for k in json.loads(row["speakers"])} if row["speakers"] else {}
        except (ValueError, TypeError, KeyError):
            moved = {}
        out = self.default_speakers(w, h)
        for k in out:
            q = moved.get(k["id"])
            if q and (k["x"], k["y"]) != (q["x"], q["y"]):
                k["x"], k["y"] = max(0, min(w - 1, q["x"])), max(0, min(h - 1, q["y"]))
                k["name"] = "ko'chirilgan"
                k["ch"] = "L" if k["x"] < w / 3 else ("R" if k["x"] >= w * 2 / 3 else "M")
        return out

    def clean_spk(self, row, val):
        """Speaker ids a broadcast goes to; [] = straight to everyone's ears (no speakers)."""
        ids = {k["id"] for k in self.room_speakers(row)}
        if val == "all":
            return sorted(ids)
        if not isinstance(val, list):
            return []
        return sorted({as_int(v, 0, 99, 0) for v in val} & ids)

    async def c_speaker_move(self, s, m):
        row = self.room_row(s.room) if s.room is not None else None
        if not row or not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Kolonkalarni faqat xona egasi yoki administrator joylashtiradi."})
            return
        spk = self.room_speakers(row)
        if m.get("reset"):
            spk = self.default_speakers(row["width"], row["height"])
            self.db.x("UPDATE rooms SET speakers='' WHERE id=?", (row["id"],))
            msg = "Kolonkalar standart joyiga qaytdi: to'rt burchak va markaz."
        else:
            k = next((k for k in spk if k["id"] == as_int(m.get("id"), 0, 99, 0)), None)
            if not k:
                return
            if any(o is not k and (o["x"], o["y"]) == (s.x, s.y) for o in spk):
                s.send({"t": "err", "msg": "Bu joyda boshqa kolonka turibdi. Yonidagi katakni tanlang."})
                return
            if self.door_at(s)[1]:
                s.send({"t": "err", "msg": "Eshik oldiga kolonka qo'yib bo'lmaydi. Yonidagi katakni tanlang."})
                return
            try:
                moved = [q for q in json.loads(row["speakers"] or "[]") if q["id"] != k["id"]]
            except (ValueError, TypeError, KeyError):
                moved = []
            moved.append({"id": k["id"], "x": s.x, "y": s.y})
            self.db.x("UPDATE rooms SET speakers=? WHERE id=?", (json.dumps(moved), row["id"]))
            msg = "Kolonka %d %d.%d ga qo'yildi." % (k["id"], s.x, s.y)
        self.to_room(row["id"], {"t": "room_update", "room": self.room_pub(self.room_row(row["id"]))})
        c = self.computers.get(row["id"])
        if c:
            c.push_state()
        s.send({"t": "ok", "msg": msg})

    # ---------- room computer ----------
    def computer(self, rid, create=True):
        c = self.computers.get(rid)
        if c is None and create:
            row = self.room_row(rid)
            if row and row["comp_on"]:
                c = self.computers[rid] = comp_mod.Computer(self, rid, self.next_sid())
        return c

    def comp_info(self, row):
        c = self.computers.get(row["id"])
        info = {"on": bool(row["comp_on"]), "access": row["comp_access"] or "all"}
        if c:
            x, y = c.xy()
            info.update(sid=c.sid, x=x, y=y, state=c.state, title=c.current.title if c.current else "")
        return info

    def drop_computer(self, rid):
        c = self.computers.pop(rid, None)
        if c:
            c.shutdown()
            self.to_room(rid, {"t": "leave", "sid": c.sid, "nick": "Kompyuter", "door": False, "quit": True})

    def send_room_audio(self, rid, out):
        c = self.computers.get(rid)
        self.wall_relay(rid, struct.unpack(">I", out[:4])[0], "Kompyuter", out, self.media_points(rid, c.spk_ids()) if c else [])
        for r in self.members(rid):
            if r.udp_addr and not r.tcp_audio and self.udp:
                self.udp.send_audio(r, out)
            else:
                r.send_frame(2, out)

    @contextlib.contextmanager
    def read_lock(self, path):
        """A room file being downloaded is not deleted under the person (files the computer saved expire)."""
        fid = os.path.basename(path)
        self.reading[fid] += 1
        try:
            yield
        finally:
            self.reading[fid] -= 1
            if self.reading[fid] <= 0:
                del self.reading[fid]

    def room_files(self, rid):
        return [dict(r) for r in self.db.q("SELECT id,name FROM files WHERE room=?", (rid,))]

    def file_path(self, fid):
        return os.path.join(DATA, "files", fid)

    def near_computer(self, s, c):
        x, y = c.xy()
        return max(abs(s.x - x), abs(s.y - y)) <= 1

    async def c_comp(self, s, m):
        if not self.can(s, "computer"):
            s.send({"t": "comp_reply", "text": "Sizga kompyuterni ishlatish huquqi berilmagan"})
            return
        c = self.computer(s.room, create=False) if s.room is not None else None
        if not c:
            s.send({"t": "comp_reply", "text": "Bu xonada kompyuter yo'q"})
            return
        if not self.near_computer(s, c):
            s.send({"t": "comp_reply", "text": "Kompyuter uzoqda. Avval yoniga boring"})
            return
        text = clean_text(m.get("cmd"), 500)

        # searching may take seconds: walking, chat and voice of this person must not wait for it
        self.spawn(self.comp_run(s, c, text, lambda txt: s.send({"t": "comp_reply", "text": txt, "cmd": text})))

    async def comp_run(self, s, c, text, reply):
        try:
            txt = await comp_mod.command(self, c, s, text)
        except Exception:
            log.exception("room computer command failed")
            txt = "Xato yuz berdi, qayta urinib ko'ring"
        reply(txt)

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    async def c_comp_state(self, s, m):
        c = self.computer(s.room, create=False) if s.room is not None else None
        if c:
            s.send({"t": "comp_state", **c.state_obj(), "near": self.near_computer(s, c)})
        else:
            s.send({"t": "comp_reply", "text": "Bu xonada kompyuter yo'q"})

    async def c_comp_move(self, s, m):
        row = self.room_row(s.room) if s.room is not None else None
        if not row or not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Kompyuterni faqat xona egasi yoki administrator ko'chira oladi."})
            return
        self.db.x("UPDATE rooms SET comp_x=?, comp_y=? WHERE id=?", (s.x, s.y, row["id"]))
        c = self.computer(row["id"], create=False)
        if c:
            self.to_room(row["id"], {"t": "move", "sid": c.sid, "x": s.x, "y": s.y, "z": 0})
            c.push_state()
        s.send({"t": "ok", "msg": "Kompyuter %d.%d ga ko'chirildi." % (s.x, s.y)})

    async def c_comp_set(self, s, m):
        row = self.room_row(as_int(m.get("room"), 0, 10**9, s.room or 0))
        if not row or not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Kompyuter sozlamasini faqat xona egasi yoki administrator o'zgartiradi."})
            return
        on = bool(m.get("on", row["comp_on"]))
        acc = m.get("access") if m.get("access") in ("all", "members", "mods") else (row["comp_access"] or "all")
        self.db.x("UPDATE rooms SET comp_on=?, comp_access=? WHERE id=?", (int(on), acc, row["id"]))
        if not on:
            self.drop_computer(row["id"])
        elif row["id"] not in self.computers and self.members(row["id"]):
            c = self.computer(row["id"])
            if c:
                self.to_room(row["id"], {"t": "join", "user": c.pub(), "door": False})

    def is_room_mod(self, s, rid):
        return bool(s.uid and self.db.one("SELECT 1 FROM room_mods WHERE room=? AND uid=?", (rid, s.uid)))

    def can_moderate(self, s, row):
        return bool(row) and (self.can_manage(s, row) or self.is_room_mod(s, row["id"]))

    def denied(self, s, kind):
        """True when the person may not use voice, media or text in the current room."""
        if s.room is None or s.admin or s.mod:
            return False
        return kind in s.deny or kind in self.room_deny.get(s.room, ())

    def room_banned(self, s, rid):
        if s.uid:
            # by account only: one address may belong to a whole university
            return bool(self.db.one("SELECT 1 FROM room_bans WHERE room=? AND uid=?", (rid, s.uid)))
        return bool(self.db.one("SELECT 1 FROM room_bans WHERE room=? AND ip=?", (rid, s.ip)))

    def person(self, s):
        return ("u", s.uid) if s.uid else ("g", s.ip, s.nick.casefold())

    def was_in(self, s, rid):
        """The room the person is in, or one the person was in lately and may still enter: a transfer queued
        there continues there after the person walked on or the connection broke."""
        if rid is None:
            return False
        if rid == s.room:
            return True
        t, pw = self.seen.get(self.person(s), {}).get(rid) or (0, "")
        row = self.room_row(rid)
        if not row or time.time() - t >= SEEN_KEEP:
            return False
        return self.can_manage(s, row) or (not self.room_banned(s, rid) and (row["pw"] or "") == pw)

    def save_place(self, s):
        if s.uid and s.room is not None:
            row = self.room_row(s.room)
            self.db.x("UPDATE users SET last_room=?, last_x=?, last_y=?, last_pw=? WHERE id=?",
                      (s.room, s.x, s.y, row["pw"] if row else "", s.uid))

    def ticket(self, row):
        """Proof that a guest was inside this room (while its password stays the same)."""
        return hmac.new(self.secret, ("%d|%s" % (row["id"], row["pw"] or "")).encode(), "sha256").hexdigest()

    def outer_room(self, s, row):
        """Where a person sent out of a room goes."""
        for a in self.ancestors(row):
            if a["id"] == MAIN_ROOM or not self.room_banned(s, a["id"]):
                return a["id"]
        return MAIN_ROOM

    def enter_room(self, s, rid, via_door=True, initial=False, pos=None):
        row = self.room_row(rid)
        old = s.room
        hatch = s.roof
        if s.roof:
            s.roof = False
            self.to_all({"t": "roof", "sid": s.sid, "nick": s.nick, "on": False, "room": rid, "room_name": row["name"]},
                        exclude=s)
        if old is not None:
            s.room = None
            self.to_room(old, {"t": "leave", "sid": s.sid, "nick": s.nick, "door": via_door, "to": rid})
            if s.media_on:
                s.media_on = False
                s.media_title = ""
        s.x, s.y = self.arrival_point(row, old)
        if pos and pos[0] >= 0 and pos[1] >= 0:
            s.x, s.y = min(pos[0], row["width"] - 1), min(pos[1], row["height"] - 1)
        s.z = 0
        s.room = rid
        self.seen.setdefault(self.person(s), {})[rid] = (time.time(), row["pw"] or "")
        s.wall_known = {}
        s.deny = set(self.deny_mem.get((rid, self.person(s)), ()))
        s.mod = bool(self.can_manage(s, row) or self.is_room_mod(s, rid))
        if s.whisper_to:
            self.stop_whisper(s)
            s.hush = time.time() + 2.0
        self.to_room(rid, {"t": "join", "user": s.pub(), "door": via_door and not initial and not hatch, "hatch": hatch},
                     exclude=s)
        c = self.computer(rid)
        users = [u.pub() for u in self.members(rid)] + ([c.pub()] if c else [])
        s.send({"t": "room", "room": self.room_pub(row), "users": users, "ticket": self.ticket(row),
                "me": s.pub(), "door": via_door and not initial and not hatch, "hatch": hatch, "from": old,
                "back": bool(initial and pos), "roof_users": self.roof_users()})
        self.save_place(s)
        self.refresh_roof()
        if c and c.state != "stopped" and c.current:
            s.send({"t": "media", "sid": c.sid, "nick": "Kompyuter", "on": True, "title": c.current.title,
                    "spk": c.spk_ids()})


    # ---------- roof ----------
    def roof_on(self):
        return bool(self.settings.get("roof_on", 1))

    def roof_users(self):
        return [{"sid": o.sid, "nick": o.nick} for o in self.sessions.values() if o.authed and o.roof]

    def top_room(self, row):
        """The room whose door is in the main room and which holds this room (the room itself if it is such)."""
        while row is not None and row["id"] != MAIN_ROOM and self.parent_of(row) != MAIN_ROOM:
            row = self.room_row(self.parent_of(row))
        return row

    def roof_hatches(self):
        """The roof lies over the main room: a hatch above every door of the main room and one in its middle."""
        main = self.room_row(MAIN_ROOM)
        out = [{"x": main["width"] // 2, "y": main["height"] // 2, "to": MAIN_ROOM, "name": main["name"], "pw": False,
                "open": False, "hatch": True, "count": len(self.members(MAIN_ROOM))}]
        for d in self.room_doors(main):
            if d["x"] == out[0]["x"] and d["y"] == out[0]["y"]:
                continue
            row = self.room_row(d["to"])
            n = len(self.members(d["to"])) + sum(len(self.members(k)) for k in self.descendants(d["to"]))
            out.append(dict(d, open=False, hatch=True, count=n, pw=bool(row and row["pw"])))
        return out

    def roof_pub(self):
        main = self.room_row(MAIN_ROOM)
        return {"id": 0, "roof": True, "name": "Tom", "descr": "", "owner_id": None, "owner": "",
                "width": main["width"], "height": main["height"], "floor": "tom", "bg_kind": "lib", "bg_name": "roof",
                "bg_file": "", "bg_vol": 100, "quality": main["quality"], "pw": False, "max_users": 10000,
                "media": "none", "doors": self.roof_hatches(), "count": len(self.roof_users()), "deny": [],
                "computer": None, "speakers": [], "door_open": False, "parent": 0, "path": [], "inner": 0,
                "file_count": 0}

    def enter_roof(self, s, initial=False):
        old = s.room
        if old is not None:
            row = self.room_row(old)
            top = self.top_room(row)
            hx, hy = (top["door_x"], top["door_y"]) if top and top["id"] != MAIN_ROOM else (None, None)
            self.save_place(s)
            s.room = None
            self.to_room(old, {"t": "leave", "sid": s.sid, "nick": s.nick, "door": False, "hatch": True, "to": 0})
            if s.media_on:
                s.media_on = False
                s.media_title = ""
            if s.whisper_to:
                self.stop_whisper(s)
        else:
            hx = hy = None
        for o in self.sessions.values():
            if o.whisper_to == s.sid:
                o.whisper_to = None
                o.hush = time.time() + 2.0
                o.send({"t": "err", "msg": "%s tomga chiqdi. Shivirlash to'xtatildi, mikrofon yopildi." % s.nick})
                o.send({"t": "whisper_denied"})
        main = self.room_row(MAIN_ROOM)
        if hx is None:
            hx, hy = main["width"] // 2, main["height"] // 2
        s.x, s.y, s.z = min(hx, main["width"] - 1), min(hy, main["height"] - 1), 0
        s.roof = True
        s.wall_known = {}
        s.deny = set()
        s.mod = False
        self.to_all({"t": "roof", "sid": s.sid, "nick": s.nick, "on": True}, exclude=s)
        s.send({"t": "room", "room": self.roof_pub(), "users": [], "ticket": "", "me": s.pub(), "door": False,
                "hatch": not initial, "from": old, "back": False, "roof_users": self.roof_users(),
                "online": sum(1 for o in self.sessions.values() if o.authed)})
        if old is not None:
            self.refresh_roof()

    async def c_roof(self, s, m):
        if s.roof:
            s.send({"t": "err", "msg": "Siz tomdasiz."})
            return
        if s.room is None:
            return
        if not self.roof_on():
            s.send({"t": "err", "msg": "Bu serverda tom yo'q."})
            return
        self.enter_roof(s)

    # ---------- audio ----------
    def relay_audio(self, s, inner):
        if s.room is None or len(inner) < 5 or len(inner) > 1400:
            return
        now = time.time()
        if now - s.audio_t >= 1.0:
            s.audio_t = now
            s.audio_count = 0
        s.audio_count += 1
        s.audio_total = getattr(s, "audio_total", 0) + 1
        if s.audio_count > 130:
            return
        stream = inner[0]
        if stream not in (0, 1):
            return
        seq = struct.unpack(">H", inner[1:3])[0]
        if seq in s.seen[stream]:
            return
        s.seen[stream].append(seq)
        if stream == 1:
            row = self.room_row(s.room)
            if row["media"] == "none" and not s.admin:
                return
            if row["media"] == "owner" and not self.can_manage(s, row):
                return
            if self.denied(s, "media"):
                return
        if stream == 0 and now < s.hush:
            if s.hush_talk:
                s.hush = now + 2.0  # still talking (voice activation of an old program): the room keeps out
            return  # these words were meant for one person who is gone: never let the whole room hear them
        if stream == 0 and s.hush_talk:
            s.hush_talk = False  # two seconds of silence passed: the next words are new ones
        if stream == 0 and s.whisper_to:
            r = self.sessions.get(s.whisper_to)
            if not r or not r.authed:
                self.lose_whisper(s)
                return
            out = struct.pack(">I", s.sid) + bytes([2]) + inner[1:]
            if r.udp_addr and not r.tcp_audio and self.udp:
                self.udp.send_audio(r, out)
            else:
                r.send_frame(2, out)
            if s.echo_voice:
                self.send_back(s, struct.pack(">I", s.sid) + inner)
            return
        if stream == 0 and (self.denied(s, "voice") or not self.can(s, "voice")):
            return
        if stream == 1 and not self.can(s, "media"):
            return
        out = struct.pack(">I", s.sid) + inner
        self.wall_relay(s.room, s.sid, s.nick, out,
                        self.media_points(s.room, s.media_spk) if stream == 1 else [(s.x, s.y)])
        for r in self.members(s.room):
            if r is s:
                continue
            if r.udp_addr and not r.tcp_audio and self.udp:
                self.udp.send_audio(r, out)
            else:
                r.send_frame(2, out)
        if s.echo_media if stream == 1 else s.echo_voice:
            self.send_back(s, out)

    def send_back(self, s, out):
        """The sender hears himself the way the room hears him: the same packet, the same network."""
        if s.udp_addr and not s.tcp_audio and self.udp:
            self.udp.send_audio(s, out)
        else:
            s.send_frame(2, out)

    async def c_echo(self, s, m):
        s.echo_voice = bool(m.get("voice"))
        s.echo_media = bool(m.get("media"))

    # ---------- connection ----------
    async def handle(self, reader, writer):
        peer = writer.get_extra_info("peername")
        ip = peer[0] if peer else "?"
        ban = self.db.one("SELECT * FROM ipbans WHERE ip=?", (ip,))
        same = sum(1 for s in self.sessions.values() if s.ip == ip and not s.is_xfer)
        per_ip = as_int(self.settings.get("max_per_ip"), 0, 1000, MAX_CONN_PER_IP)
        s = Session(self, reader, writer, ip)
        if (per_ip and same >= per_ip) or len(self.sessions) >= MAX_CONN * 2:
            s.send({"t": "auth_err", "code": "busy", "msg": "Shu internet manzilidan ulanishlar juda ko'p. Birozdan keyin "
                    "qayta urinib ko'ring." if len(self.sessions) < MAX_CONN * 2 else "Server to'la, keyinroq urinib ko'ring."})
            try:
                await asyncio.wait_for(writer.drain(), 5)
            except Exception:
                pass
            s.close()
            return
        if ban and ban["until"] > time.time():
            s.ipban = (ban["until"], ban["reason"] or "")
        self.sessions[s.sid] = s
        try:
            s.send({"t": "hello", "server": "Shams Talk", "version": VERSION, "proto": PROTO})
            while not s.closed:
                timeout = as_int(self.settings.get("user_timeout"), 20, 3600, 60) if s.authed else 30
                hdr = await asyncio.wait_for(reader.readexactly(5), timeout)
                ln, typ = struct.unpack(">IB", hdr)
                if ln < 1 or ln > MAX_FRAME:
                    break
                payload = await asyncio.wait_for(reader.readexactly(ln - 1), 30)
                s.bytes_in += ln + 4
                s.last_rx = time.time()
                if typ == 1:
                    try:
                        msg = json.loads(payload.decode())
                    except Exception:
                        break
                    if not isinstance(msg, dict):
                        break
                    if msg.get("t") == "xfer" and not s.authed:
                        s.is_xfer = True
                        await self.xfer(s, msg)
                        break
                    if not self.rate_ok(s, msg.get("t")):
                        continue
                    if s.authed and msg.get("t") in FLOOD_KINDS and not self.flood_ok(s):
                        continue
                    await self.dispatch(s, msg)
                elif typ == 2 and s.authed:
                    self.relay_audio(s, payload)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ssl.SSLError):
            pass
        except Exception:
            log.exception("session error")
        finally:
            await self.drop(s)

    def rate_ok(self, s, t):
        now = time.time()
        s.cmd_tokens = min(60.0, s.cmd_tokens + (now - s.cmd_t) * 30)
        s.cmd_t = now
        if t in ("up_chunk",):
            return True
        if s.cmd_tokens < 1:
            return False
        s.cmd_tokens -= 1
        return True

    async def drop(self, s):
        if s.sid in self.sessions:
            del self.sessions[s.sid]
            self.gone_in += s.bytes_in
            self.gone_out += s.bytes_out
            if s.authed:
                log.info("left: %s, %d s, udp=%s tcp_audio=%s, in %d KB, out %d KB, voice packets %d",
                         s.nick, int(time.time() - s.connected_at), bool(s.udp_addr), s.tcp_audio,
                         s.bytes_in // 1024, s.bytes_out // 1024, getattr(s, "audio_total", 0))
        for up in s.uploads.values():
            try:
                up["fh"].close()
                os.remove(up["path"])
            except Exception:
                pass
        s.uploads.clear()
        self.xtokens.pop(s.xtoken, None)
        if s.authed:
            self.conn_cycle(s)
            for o in self.sessions.values():
                if o.whisper_to == s.sid:
                    self.lose_whisper(o, s.nick)
            if s.whisper_to:
                self.stop_whisper(s)
            if s.room is not None:
                self.save_place(s)
                rid = s.room
                s.room = None
                self.to_room(rid, {"t": "leave", "sid": s.sid, "nick": s.nick, "door": False, "quit": True})
                self.refresh_roof()
            s.roof = False
            s.authed = False
            self.to_all({"t": "offline", "nick": s.nick, "sid": s.sid})
        s.close()

    def login_blocked(self, ip, login=""):
        """Wrong passwords are counted per login; the address itself is blocked only after many more of them."""
        now = time.time()
        n = as_int(self.settings.get("login_attempts"), 0, 1000, 10)
        win = as_int(self.settings.get("login_block_min"), 1, 10000, 10) * 60
        for key, lim in (((ip, login), n), ((ip, None), n * 5)):
            self.fail_ip[key] = lst = [t for t in self.fail_ip[key] if now - t < win]
            if not lst:
                del self.fail_ip[key]
            if n and len(lst) >= lim:
                return True
        return False

    @staticmethod
    def flood_key(ip, login):
        return (ip, login or "*mehmon")

    def conn_cycle(self, s):
        """Someone who was in has left. N such exits within the window: the next login waits."""
        st = self.settings
        if not as_int(st.get("flood_conn_on"), 0, 1, 1):
            return
        n = as_int(st.get("flood_conn_count"), 1, 100, 2)
        win = as_int(st.get("flood_conn_win"), 1, 3600, 20)
        wait = as_int(st.get("flood_conn_wait"), 1, 3600, 30)
        now = time.time()
        if len(self.conn_hist) > 5000:
            self.conn_hist = {k: v for k, v in self.conn_hist.items() if v and now - v[-1] < 3600}
        if len(self.conn_wait) > 5000:
            self.conn_wait = {k: v for k, v in self.conn_wait.items() if v[0] > now}
        if len(self.flood_told) > 5000:
            self.flood_told = {k: v for k, v in self.flood_told.items() if now - v < 300}
        key = self.flood_key(s.ip, "" if s.guest else s.login)
        lst = [t for t in self.conn_hist.get(key, []) if now - t < win] + [now]
        if len(lst) < n:
            self.conn_hist[key] = lst
            return
        self.conn_hist.pop(key, None)
        self.conn_wait[key] = (now + wait, s.nick)
        who = s.nick if s.guest else "%s (login %s)" % (s.nick, s.login)
        log.info("flood: %s %s, waits %d s", who, s.ip, wait)
        self.alog(None, "tez kirib-chiqqani uchun kutishga qo'ydi", who,
                  "%d soniyada %d marta, manzil %s, kutish %d soniya" % (win, len(lst), s.ip, wait))
        if now - self.flood_told.get(key, 0) < 300:
            return
        self.flood_told[key] = now
        for o in self.sessions.values():
            if o.authed and o.admin and o is not s:
                o.send({"t": "sys", "text": "%s %d soniya ichida %d marta kirib-chiqdi, %d soniya kutadi. Manzil %s." % (
                    who, win, len(lst), wait, s.ip)})

    def flood_left(self, ip, login):
        """Seconds this account still waits after leaving and coming back too fast; 0 = may come in."""
        key = self.flood_key(ip, login)
        w = self.conn_wait.get(key)
        if not w:
            return 0
        left = w[0] - time.time()
        if left <= 0 or not as_int(self.settings.get("flood_conn_on"), 0, 1, 1):
            del self.conn_wait[key]
            return 0
        return int(left) + (left > int(left))

    def login_failed(self, ip, login=""):
        self.fail_ip[(ip, login)].append(time.time())
        self.fail_ip[(ip, None)].append(time.time())

    def update_info(self, s=None, channel=None):
        """The published update; a tester (official server) gets the test version when it is newer."""
        if channel is None and s is not None and self.dev and self.dev.is_tester(s):
            main, test = self.update_info(channel="all"), self.update_info(channel="test")
            if test and (not main or vtuple(test["version"]) > vtuple(main["version"])):
                return test
            return main
        p = os.path.join(DATA, "update", "update_test.json" if channel == "test" else "update.json")
        try:
            with open(p, encoding="utf-8") as fh:
                info = json.load(fh)
            f = os.path.join(DATA, "update", os.path.basename(info["file"]))
            if not os.path.exists(f):
                return None
            out = {"version": str(info["version"]), "size": os.path.getsize(f), "sha256": info["sha256"],
                   "notes": info.get("notes", ""), "notes_ru": info.get("notes_ru", ""), "auto": bool(info.get("auto"))}
            if info.get("sig"):
                out["sig"] = info["sig"]
                out["size"] = info.get("size", out["size"])  # signed as published; a broken file fails its sha256
            if channel == "test":
                out["channel"] = "test"
            return out
        except Exception:
            return None

    async def c_dir_admin(self, s, m):
        """The open servers and the complaints about them: only the main administrator of the official server."""
        need = {"hide": "dir_hide", "show": "dir_hide", "block": "dir_hide", "unblock": "dir_hide", "verify": "dir_verify",
                "unverify": "dir_verify", "close": "reports"}.get(m.get("act"), "view")
        if not self.directory or not self.dev or not self.dev.can(s, need):
            s.send({"t": "err", "msg": "Bunga huquqingiz yo'q."})
            return
        s.send(self.directory.admin_act(s, m) if m.get("act") else self.directory.admin_msg())

    async def fb_who(self, s, m):
        """(uid, login, nick) from a login and password sent with the question, or (None, '', '')."""
        login = clean_text(m.get("login"), 20).lower()
        pw = m.get("password") if isinstance(m.get("password"), str) else ""
        if not login or not pw:
            return None, "", ""
        u = self.db.one("SELECT * FROM users WHERE login=?", (login,))
        loop = asyncio.get_running_loop()
        if not u or not await loop.run_in_executor(None, check_pw, pw, u["pw"]):
            self.login_failed(s.ip, login)
            return False, "", ""
        return u["id"], u["login"], u["nick"]

    async def fb_unauth(self, s, m):
        """Suggestions without a session: from a private server, the start menu or a guest (by its ticket)."""
        uid, login, nick = await self.fb_who(s, m)
        if uid is False:
            return {"t": m["t"], "ok": False, "msg": "Login yoki parol noto'g'ri."}
        return self.fb_do(s, m, uid, login, nick)

    def fb_do(self, s, m, uid, login, nick):
        t = m.get("t")
        tickets = [clean_text(x, 64) for x in (m.get("tickets") or []) if isinstance(x, str)]
        if t == "fb_send":
            return self.dev.fb_send(s, m, uid, login, nick)
        if t == "fb_mine":
            return {"t": "fb_mine", "ok": True, "items": self.dev.fb_mine(uid, tickets)}
        if t == "fb_seen":
            self.dev.fb_seen(uid, tickets, as_int(m.get("id"), 0, 10**9, 0))
            return {"t": "fb_seen", "ok": True}
        if t == "fb_answer":
            err = self.dev.fb_answer_by_user(uid, tickets, as_int(m.get("id"), 0, 10**9, 0), m.get("text"), nick or "mehmon")
            return {"t": "fb_answer", "ok": not err, "msg": err or "Yuborildi"}
        return {"t": t, "ok": False, "msg": "?"}

    async def c_fb(self, s, m):
        """The same while logged in to the official server: the account is the session's."""
        if not self.dev:
            s.send({"t": "err", "msg": "Takliflar faqat rasmiy serverga yuboriladi."})
            return
        m = dict(m, t=m.get("op"))
        s.send(self.fb_do(s, m, s.uid or None, s.login or "", s.nick))

    async def c_dev(self, s, m):
        """The developer panel: every operation checks its own right."""
        d = self.dev
        if not d:
            s.send({"t": "err", "msg": "Ishlab chiquvchi paneli faqat rasmiy serverda."})
            return
        op = m.get("op")
        need = {"overview": "view", "admins": "view", "admin_set": "sysadmins", "admin_remove": "sysadmins",
                "me": "view", "feedback": "feedback", "fb_act": "feedback", "announce": "announce",
                "announcements": "announce", "stats": "stats", "log": "server", "maint": "server", "restart": "server",
                "devlog": "view", "releases": "release", "release_meta": "release", "release_publish": "release",
                "release_promote": "release", "release_stop_test": "release", "release_back": "release",
                "release_drop": "release", "testers": "testers", "tester_act": "testers", "tester_request": None}.get(op, "?")
        if need == "?" or (need and not d.can(s, need)):
            s.send({"t": "err", "msg": "Bunga huquqingiz yo'q."})
            return
        res = None
        if op == "overview":
            res = {"t": "dev_overview", **d.overview()}
        elif op == "admins":
            res = {"t": "dev_admins", "items": d.admins(), "mine": sorted(d.rights_of(s)), "rights": dev_mod.RIGHTS}
        elif op == "admin_set":
            res = d.admin_set(s, m) or {"t": "dev_admins", "items": d.admins(), "mine": sorted(d.rights_of(s)),
                                        "rights": dev_mod.RIGHTS, "said": "Saqlandi"}
        elif op == "admin_remove":
            res = d.admin_remove(s, m) or {"t": "dev_admins", "items": d.admins(), "mine": sorted(d.rights_of(s)),
                                           "rights": dev_mod.RIGHTS, "said": "Olib tashlandi"}
        elif op == "me":
            res = d.me_set(s, m) or {"t": "ok", "msg": "Saqlandi"}
        elif op == "feedback":
            res = d.fb_list(m)
        elif op == "fb_act":
            r = d.fb_act(s, m)
            res = r if isinstance(r, dict) else (r or dict(d.fb_list({"which": m.get("which")}), said="Bajarildi"))
        elif op == "announce":
            res = d.announce(s, m)
        elif op == "announcements":
            res = {"t": "dev_announcements", "items": d.announcements()}
        elif op == "stats":
            res = {"t": "dev_stats", "items": d.stats()}
        elif op == "log":
            res = {"t": "dev_log_lines", "lines": d.log_tail()}
        elif op == "devlog":
            res = {"t": "dev_devlog", "items": d.dev_log()}
        elif op == "maint":
            on = int(bool(m.get("on")))
            self.save_setting("maint", on)
            self.alog(s, "dev_maint_" + ("on" if on else "off"))
            res = {"t": "ok", "msg": "Texnik ishlar rejimi yoqildi: faqat adminlar kira oladi" if on else
                   "Texnik ishlar rejimi o'chirildi"}
        elif op == "restart":
            d.restart_at = time.time() + 60
            self.to_all({"t": "sys", "text": "Server 1 daqiqadan keyin qayta ishga tushadi. Bir oz kutib, qayta kiring."})
            self.alog(s, "dev_restart")
            res = {"t": "ok", "msg": "Server 1 daqiqadan keyin qayta ishga tushadi"}
        elif op == "releases":
            res = {"t": "dev_releases", **d.release_state()}
        elif op in ("release_meta", "release_publish", "release_drop"):
            res = getattr(d, op)(s, m) or {"t": "dev_releases", **d.release_state(), "said": "Bajarildi"}
        elif op in ("release_promote", "release_stop_test", "release_back"):
            res = getattr(d, op)(s) or {"t": "dev_releases", **d.release_state(), "said": "Bajarildi"}
        elif op == "testers":
            res = {"t": "dev_testers", "items": d.testers()}
        elif op == "tester_act":
            res = d.tester_act(s, m) or {"t": "dev_testers", "items": d.testers(), "said": "Bajarildi"}
        elif op == "tester_request":
            msg = d.tester_request(s, bool(m.get("on")))
            if m.get("quiet") and not msg.startswith("So'rovingiz yuborildi"):
                return  # asked again at every login: nothing new to say
            res = {"t": "ok", "msg": msg}
        if isinstance(res, str):
            res = {"t": "err", "msg": res}
        s.send(res)

    def tell_notices(self, s):
        """What the official server asked the administrators of this server to read (each one once)."""
        for n in self.notices_for_admins:
            key = "notice_seen_%d" % s.uid
            seen = self.settings.get(key) or []
            if n["id"] in seen:
                continue
            s.send({"t": "sys", "text": "Shams Talk ishlab chiquvchilaridan: " + n["uz"],
                    "text_ru": ("От разработчиков Shams Talk: " + n["ru"]) if n.get("ru") else "",
                    "text_en": ("From the Shams Talk developers: " + n["en"]) if n.get("en") else ""})
            self.save_setting(key, (seen + [n["id"]])[-50:])

    # ---------- a newer server version: the server finds it itself and tells its administrators ----------
    def fetch_server_update(self):
        """The signed list of GitHub Releases (the one 'shamstalk-server update' uses). None when there is nothing
        newer, or when the list is not ours: a broken or foreign list never reaches anyone."""
        import sys as _sys
        import urllib.request
        import trust
        req = urllib.request.Request(CONF.get("update_url"), headers={"User-Agent": "ShamsTalk-server/" + VERSION})
        with urllib.request.urlopen(req, timeout=20) as r:
            info = json.loads(r.read(1 << 20).decode())
        ver = str(info.get("version") or "")
        if not ver or vtuple(ver) <= vtuple(VERSION):
            return None
        pkgs = info.get("packages") or {}
        kind = "linux-x64" if _sys.platform.startswith("linux") else "windows-x64"
        if kind not in pkgs and pkgs:
            kind = sorted(pkgs)[0]
        pkg = pkgs.get(kind) or {}
        signed = {"version": ver, "kind": kind, "sha256": pkg.get("sha256"), "size": pkg.get("size")}
        if not trust.check(trust.UPDATE_PUB, trust.canon(signed), pkg.get("sig", "")):
            log.warning("the server update list has a wrong signature: ignored")
            return None
        notes = info.get("notes") if isinstance(info.get("notes"), dict) else {}
        notes = {k: str(notes.get(k) or "")[:600] for k in ("uz", "ru", "en")} if notes else {}
        important = bool(info.get("important"))
        if notes or important:
            part = {"version": ver, "notes": info.get("notes"), "important": info.get("important")}
            if not trust.check(trust.UPDATE_PUB, trust.canon(part), info.get("notes_sig", "")):
                notes, important = {}, False  # the version itself is signed; only the words are dropped
        return {"version": ver, "notes": notes, "important": important}

    async def server_update_loop(self):
        if DIRECTORY or not CONF.flag("update_check") or not CONF.get("update_url"):
            return  # the official server is updated from our sources, not from the packages
        await asyncio.sleep(float(os.environ.get("SHAMS_UPDATE_CHECK_FIRST") or 300))  # shorter only in tests
        loop = asyncio.get_running_loop()
        while True:
            try:
                new = await loop.run_in_executor(None, self.fetch_server_update)
            except Exception as e:  # no internet, GitHub out of reach: quietly next time
                log.info("server update check failed: %s", type(e).__name__)
                new = self.server_new
            if new and new != self.server_new:
                self.server_new = new
                log.info("new server version available: %s", new["version"])
                self.write_status()  # 'shamstalk-server status' and the Windows window show it at once
                for o in list(self.sessions.values()):
                    self.tell_server_update(o)
            await asyncio.sleep(6 * 3600)

    def tell_server_update(self, s):
        """The owner and the administrators who may change the server's settings: once for every version,
        an important one at every login until the server is updated."""
        n = self.server_new
        if not n or not (s.authed and s.uid and self.can(s, "server_config")):
            return
        key = "srvupd_seen_%d" % s.uid
        row = self.db.one("SELECT v FROM settings WHERE k=?", (key,))
        if row and not n["important"] and json.loads(row["v"]) == n["version"]:
            return
        notes, ver, imp = n["notes"], n["version"], n["important"]
        how_uz = "Yangilash: SSH'da sudo shamstalk-server update, Windows'da server oynasidagi Yangilanishlar tugmasi."
        how_ru = "Обновление: по SSH sudo shamstalk-server update, в Windows кнопка Обновления в окне сервера."
        how_en = "To update: sudo shamstalk-server update over SSH, or the Updates button in the server window on Windows."
        s.send({"t": "sys",
                "text": "%sServeringiz uchun yangi versiya chiqdi: %s (sizda %s).%s %s" % (
                    "Muhim yangilanish. " if imp else "", ver, VERSION,
                    (" Nima yangi: " + notes["uz"]) if notes.get("uz") else "", how_uz),
                "text_ru": "%sДля вашего сервера вышла новая версия: %s (у вас %s).%s %s" % (
                    "Важное обновление. " if imp else "", ver, VERSION,
                    (" Что нового: " + notes["ru"]) if notes.get("ru") else "", how_ru),
                "text_en": "%sA new version of your server is out: %s (you have %s).%s %s" % (
                    "Important update. " if imp else "", ver, VERSION,
                    (" What is new: " + notes["en"]) if notes.get("en") else "", how_en)})
        self.db.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (key, json.dumps(ver)))

    def take_notices(self, notices):
        """From the answer of the official server to our announcement: kept, told to the admins online now."""
        if not notices:
            return
        known = {n["id"] for n in self.notices_for_admins}
        new = [n for n in notices if isinstance(n, dict) and n.get("id") not in known]
        self.notices_for_admins = (self.notices_for_admins + new)[-20:]
        self.save_setting("official_notices", self.notices_for_admins)
        for o in list(self.sessions.values()):
            if o.authed and o.admin and o.uid:
                self.tell_notices(o)

    async def c_check_update(self, s, m):
        info = self.update_info(s)
        s.send(dict({"t": "update", "manual": True}, **info) if info else {"t": "update", "manual": True, "version": ""})

    async def finish_auth(self, s):
        if sum(1 for o in self.sessions.values() if o.authed) >= as_int(self.settings.get("max_users"), 1, 100000, 300) \
                and not s.admin:
            s.send({"t": "auth_err", "code": "busy", "msg": "Server to'la, keyinroq urinib ko'ring."})
            return
        if self.settings.get("maint") and not s.admin:
            s.send({"t": "auth_err", "code": "busy", "msg": "Serverda texnik ishlar olib borilyapti. Keyinroq kiring."})
            return
        s.xtoken = secrets.token_hex(24)
        self.xtokens[s.xtoken] = s.sid
        s.authed = True
        self.load_rights(s)
        if s.uid:
            self.db.x("UPDATE users SET last_login=? WHERE id=?", (time.time(), s.uid))
        self.served += 1
        self.peak = max(self.peak, sum(1 for o in self.sessions.values() if o.authed))
        s.send({"t": "auth_ok", "version": VERSION, "sid": s.sid, "uid": s.uid, "key": base64.b64encode(s.key).decode(), "udp_port": UDP_PORT,
                "nick": s.nick, "admin": s.admin, "guest": s.guest, "account": s.login,
                "floors": FLOORS, "bg_lib": BG_LIB, "qualities": QUALITIES,
                "rights": sorted(s.rights), "root": s.root, "server_name": self.settings.get("server_name", ""),
                "xfer": s.xtoken, "directory": bool(self.directory) and s.root,
                "dev": sorted(self.dev.rights_of(s)) if self.dev else []})
        if self.dev:
            self.dev.on_login(s)
            self.dev.on_login_announcements(s)
        if self.notices_for_admins and s.admin:
            self.tell_notices(s)
        self.tell_server_update(s)
        self.send_motd(s)
        self.to_all({"t": "online", "nick": s.nick, "sid": s.sid}, exclude=s)
        info = self.update_info(s)
        if info and s.client_version and not s.menu_update and vtuple(info["version"]) > vtuple(s.client_version):
            s.waiting_update = True
            s.send(dict({"t": "update", "pre": True}, **info))
            return
        self.enter_first(s)
        if s.want_room:  # the servers window asked for a room by its name
            name, pw = s.want_room
            s.want_room = None
            row = self.db.one("SELECT id FROM rooms WHERE lower(name)=?", (name.lower(),))
            if row:
                self.spawn(self.go_room(s, row["id"], pw or None))
            else:
                s.send({"t": "err", "msg": "Bunday xona topilmadi: %s" % name})
        if info and not s.menu_update:
            s.send(dict({"t": "update"}, **info))

    async def c_enter(self, s, m):
        if getattr(s, "waiting_update", False) and s.room is None and not s.roof:
            s.waiting_update = False
            self.enter_first(s)

    async def update_watch(self):
        p = os.path.join(DATA, "update", "update.json")
        pt = os.path.join(DATA, "update", "update_test.json")
        last = os.path.getmtime(p) if os.path.exists(p) else 0
        last_t = os.path.getmtime(pt) if os.path.exists(pt) else 0
        while True:
            await asyncio.sleep(5)
            cur_t = os.path.getmtime(pt) if os.path.exists(pt) else 0
            if cur_t != last_t:
                last_t = cur_t
                info = self.update_info(channel="test")
                if info and self.dev:
                    log.info("test version published: %s", info["version"])
                    for o in list(self.sessions.values()):
                        if o.authed and self.dev.is_tester(o) and vtuple(info["version"]) > vtuple(o.client_version or "0"):
                            o.send(dict({"t": "update", "live": True}, **info))
            cur = os.path.getmtime(p) if os.path.exists(p) else 0
            if cur != last:
                last = cur
                await asyncio.sleep(2)
                info = self.update_info()
                if info and info.get("auto"):
                    log.info("silent fix published (installed at the next login): %s", info["version"])
                elif info:
                    log.info("new version published: %s", info["version"])
                    for o in list(self.sessions.values()):
                        if o.authed and (not o.client_version or vtuple(info["version"]) > vtuple(o.client_version)):
                            o.send(dict({"t": "update", "live": True}, **self.update_info(o)))

    async def dispatch(self, s, m):
        t = m.get("t")
        loop = asyncio.get_running_loop()
        if t == "ka":
            return
        if t == "ping":
            s.send({"t": "pong", "ts": m.get("ts")})
            return
        if not s.authed and "roof" in m:
            s.want_roof = bool(m.get("roof"))
        if s.authed and s.roof and t not in ROOF_OK:
            s.send({"t": "err", "msg": "Tomda bu ishlamaydi. Avval xonaga tushing."})
            return
        if not s.authed:
            if t == "version":
                info = self.update_info()
                s.send(dict({"t": "version_info", "server": VERSION}, **(info or {"version": ""})))
                return
            if t.startswith("dir_") and self.directory:
                await self.directory.handle(s, m)
                return
            if t == "team" and self.dev:
                s.send({"t": "team", "team": self.dev.team_blob()})
                return
            if t.startswith("fb_") and self.dev:
                s.send(await self.fb_unauth(s, m))
                return
            if t in ("login", "register", "guest"):
                s.client_version = clean_text(m.get("client_version"), 20)
                room = clean_text(m.get("room_name"), 60)
                s.want_room = (room, m.get("room_pw") if isinstance(m.get("room_pw"), str) else "") if room else None
                s.menu_update = bool(m.get("menu_update"))
                s.place = m.get("place") if isinstance(m.get("place"), dict) else {}
            if t in ("login", "guest"):
                left = self.flood_left(s.ip, clean_text(m.get("login"), 20).lower() if t == "login" else "")
                if left:
                    s.send({"t": "auth_err", "code": "wait", "flood": True, "wait": left,
                            "msg": "Juda tez qayta ulanyapsiz. %d soniyadan keyin qayta urinib ko'ring." % left})
                    return
            if t in ("register", "guest") and s.ipban:
                s.send({"t": "auth_err", "msg": self.ban_text(*s.ipban)})
                return
            if t in ("login", "register") and self.login_blocked(s.ip, clean_text(m.get("login"), 32).lower()):
                s.send({"t": "auth_err", "code": "wait", "msg": "Juda ko'p urinish. %d daqiqadan keyin qayta urinib ko'ring."
                        % as_int(self.settings.get("login_block_min"), 1, 10000, 10)})
                return
            if t == "login":
                login = clean_text(m.get("login"), 20).lower()
                pw = m.get("password") if isinstance(m.get("password"), str) else ""
                row = self.db.one("SELECT * FROM users WHERE login=?", (login,))
                ok = row is not None and await loop.run_in_executor(None, check_pw, pw[:128], row["pw"])
                if not ok:
                    self.login_failed(s.ip, login)
                    s.send({"t": "auth_err", "code": "bad_login", "msg": "Login yoki parol noto'g'ri."})
                    return
                if row["disabled"]:
                    s.send({"t": "auth_err", "msg": "Bu akkaunt o'chirilgan (nofaol). Administratorga murojaat qiling."})
                    return
                if row["banned"]:
                    if row["ban_until"] and row["ban_until"] < time.time():
                        self.db.x("UPDATE users SET banned=0, ban_until=0, ban_reason='', ban_by='' WHERE id=?", (row["id"],))
                    else:
                        s.send({"t": "auth_err", "msg": self.ban_text(row["ban_until"] or FOREVER, row["ban_reason"] or "")})
                        return
                if s.ipban and not row["admin"]:
                    s.send({"t": "auth_err", "msg": self.ban_text(*s.ipban)})
                    return
                multi = bool(row["admin"]) or "multi_login" in self.row_rights(row)
                if not multi:
                    for o in list(self.sessions.values()):
                        if o.authed and o.uid == row["id"]:
                            o.send({"t": "kicked", "msg": "Akkauntingizga boshqa joydan kirildi."})
                            await self.drop(o)
                s.uid, s.login, s.nick, s.admin = row["id"], row["login"], row["nick"], bool(row["admin"])
                await self.finish_auth(s)
            elif t == "register":
                login = clean_text(m.get("login"), 32).lower()
                nick = clean_text(m.get("nick"), 24)
                pw = m.get("password") if isinstance(m.get("password"), str) else ""
                code = clean_text(m.get("admin_code"), 32).upper()
                if not LOGIN_RE.match(login):
                    s.send({"t": "auth_err", "msg": "Login 3-20 belgi: lotin yoki kirill harflari, raqam va pastki chiziq."})
                    return
                if LATIN_RE.search(login) and CYR_RE.search(login):
                    s.send({"t": "auth_err", "msg": "Loginda lotin va kirill harflarini aralashtirmang: yoki faqat lotin, yoki faqat kirill."})
                    return
                if len(pw) < 8 or len(pw) > 128:
                    s.send({"t": "auth_err", "msg": "Parol kamida 8 belgi bo'lsin."})
                    return
                if len(nick) < 2:
                    s.send({"t": "auth_err", "msg": "Ism kamida 2 harf bo'lsin."})
                    return
                if self.db.one("SELECT 1 FROM users WHERE login=?", (login,)):
                    s.send({"t": "auth_err", "msg": "Bu login band."})
                    return
                if self.nick_taken(nick):
                    s.send({"t": "auth_err", "msg": "Bu ism band. Boshqa ism yozing."})
                    return
                if not self.settings.get("reg_open", 1) and not code:
                    s.send({"t": "auth_err", "msg": "Ro'yxatdan o'tish yopiq. Akkaunt olish uchun administratorga murojaat qiling."})
                    return
                is_admin = False
                real = self.admin_code()
                if code:
                    if real and hmac.compare_digest(code.encode(), real.encode()):
                        is_admin = True
                    else:
                        self.login_failed(s.ip, login)
                        s.send({"t": "auth_err", "msg": "Admin kodi noto'g'ri."})
                        return
                h = await loop.run_in_executor(None, hash_pw, pw)
                no_root = not self.db.one("SELECT 1 FROM users WHERE root=1")
                if self.db.one("SELECT 1 FROM users WHERE login=?", (login,)):
                    s.send({"t": "auth_err", "msg": "Bu login band."})
                    return
                cur = self.db.x("INSERT INTO users(id,login,nick,pw,admin,created,root) VALUES(?,?,?,?,?,?,?)",
                                (self.db.new_id("users"), login, nick, h, int(is_admin), time.time(), int(is_admin and no_root)))
                if is_admin:
                    try:
                        os.remove(os.path.join(DATA, "admin_code.txt"))
                    except OSError:
                        pass
                    self.ensure_admin_code()
                    self.to_all({"t": "admin_new", "nick": nick, "by": ""})
                s.uid, s.login, s.nick, s.admin = cur.lastrowid, login, nick, is_admin
                log.info("registered %s admin=%s", login, is_admin)
                if self.dev:
                    self.dev.on_register()
                await self.finish_auth(s)
            elif t == "guest":
                if not self.settings.get("guest_allowed", 1):
                    s.send({"t": "auth_err", "msg": "Server hozir mehmonlarni qabul qilmayapti. Ro'yxatdan o'ting yoki akkaunt bilan kiring."})
                    return
                nick = clean_text(m.get("nick"), 24)
                if len(nick) < 2:
                    s.send({"t": "auth_err", "msg": "Ism kamida 2 harf bo'lsin."})
                    return
                s.guest = True
                base = nick + " (mehmon)"
                for o in list(self.sessions.values()):
                    # my own old connection that broke a moment ago
                    if o.authed and o.guest and o.ip == s.ip and o.nick == base and time.time() - o.last_rx > 12:
                        await self.drop(o)
                names = {o.nick.casefold() for o in self.sessions.values() if o.authed}
                s.nick, n = base, 2
                while s.nick.casefold() in names:
                    s.nick, n = "%s %d (mehmon)" % (nick, n), n + 1
                await self.finish_auth(s)
            return

        h = getattr(self, "c_" + str(t), None) if isinstance(t, str) and re.match(r"^[a-z_]{1,24}$", t) else None
        if h:
            await h(s, m)

    # ---------- commands ----------
    async def c_audio_tcp(self, s, m):
        s.tcp_audio = bool(m.get("on"))

    async def c_move(self, s, m):
        now = time.time()
        if s.room is None and not s.roof:
            return
        # a jittery network delivers several steps at once: allow short bursts, limit only the average speed
        s.move_tokens = min(8.0, s.move_tokens + (now - s.last_move) * 20)
        s.last_move = now
        if s.move_tokens < 1:
            s.send({"t": "moved", "x": s.x, "y": s.y, "z": s.z})
            return
        if s.z:
            s.send({"t": "moved", "x": s.x, "y": s.y, "z": s.z})
            return
        dx, dy = as_int(m.get("dx"), -1, 1, 0), as_int(m.get("dy"), -1, 1, 0)
        row = self.room_row(s.room) if not s.roof else self.room_row(MAIN_ROOM)
        nx, ny = s.x + dx, s.y + dy
        if not (0 <= nx < row["width"] and 0 <= ny < row["height"]):
            s.send({"t": "wall"})
            return
        s.move_tokens -= 1
        s.x, s.y, s.z = nx, ny, 0
        self.to_room(s.room, {"t": "move", "sid": s.sid, "x": s.x, "y": s.y, "z": s.z, "step": True}, exclude=s)
        s.send({"t": "moved", "x": s.x, "y": s.y, "z": s.z})

    async def c_turn(self, s, m):
        s.f = as_int(m.get("f"), 0, 7, 0)
        if s.roof:
            return
        self.to_room(s.room, {"t": "turn", "sid": s.sid, "f": s.f}, exclude=s)

    async def c_sit(self, s, m):
        s.z = 0 if s.z else 1
        self.to_room(s.room, {"t": "move", "sid": s.sid, "x": s.x, "y": s.y, "z": s.z, "sit": True})

    def door_at(self, s):
        if s.roof:
            return None, next((d for d in self.roof_hatches() if d["x"] == s.x and d["y"] == s.y), None)
        if s.room is None:
            return None, None
        row = self.room_row(s.room)
        for d in self.room_doors(row):
            if d["x"] == s.x and d["y"] == s.y:
                return row, d
        return row, None

    async def c_door(self, s, m):
        row, d = self.door_at(s)
        if not d:
            s.send({"t": "err", "msg": "Bu yerda eshik yo'q."})
            return
        await self.go_room(s, d["to"], m.get("pw"), door_xy=(d["x"], d["y"]), open_door=bool(d.get("open")))

    async def c_goto(self, s, m):
        await self.go_room(s, as_int(m.get("room"), 0, 10**9, 0), m.get("pw"))

    async def go_room(self, s, rid, pw, door_xy=None, open_door=False):
        row = self.room_row(rid)
        if not row:
            s.send({"t": "err", "msg": "Bunday xona yo'q."})
            return
        if rid == s.room or (s.room is None and not s.roof):
            return
        inside = {MAIN_ROOM} if s.roof else {s.room} | {a["id"] for a in self.ancestors(self.room_row(s.room))}
        for a in self.ancestors(row):
            if a["id"] in inside or a["id"] == MAIN_ROOM or self.can_manage(s, a):
                continue
            if self.room_banned(s, a["id"]):
                s.send({"t": "err", "msg": "Siz %s xonasidan bloklangansiz, uning ichidagi xonalarga ham kira olmaysiz." % a["name"]})
                return
            if a["pw"]:
                s.send({"t": "err", "msg": "Bu xona parolli %s xonasining ichida. Avval o'sha xonaga kiring." % a["name"]})
                return
        if row["pw"] and rid not in inside and not self.can_manage(s, row) and not open_door:
            if not isinstance(pw, str) or not pw:
                s.send({"t": "need_pw", "room": rid, "name": row["name"]})
                return
            key = (rid, self.person(s)[:2])
            self.fail_room[key] = [t for t in self.fail_room[key] if time.time() - t < 600]
            if len(self.fail_room[key]) >= 10:
                s.send({"t": "err", "msg": "Xona paroli ko'p marta noto'g'ri yozildi. 10 daqiqadan keyin qayta urinib ko'ring."})
                return
            self.fail_room[key].append(time.time())  # counted first: parallel tries must not slip through
            loop = asyncio.get_running_loop()
            ok = await loop.run_in_executor(None, check_pw, pw[:64], row["pw"])
            if not ok:
                s.send({"t": "err", "msg": "Xona paroli noto'g'ri."})
                return
            self.fail_room.pop(key, None)
            if (s.room is None and not s.roof) or not self.room_row(rid):
                return
        if rid in inside and not s.roof and self.room_banned(s, rid) and not self.can_manage(s, row):
            rid = self.outer_room(s, row)  # leaving an inner room must always be possible
            row = self.room_row(rid)
        if self.room_banned(s, rid) and not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Siz bu xonaga kirishdan bloklangansiz."})
            return
        if len(self.members(rid)) >= row["max_users"] and rid not in inside and not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Xona to'la."})
            return
        if door_xy and not s.roof:
            self.to_room(s.room, {"t": "door", "x": door_xy[0], "y": door_xy[1]}, exclude=s)
        self.enter_room(s, rid, via_door=True)

    async def c_knock(self, s, m):
        row, d = self.door_at(s)
        if not d:
            s.send({"t": "err", "msg": "Taqillatish uchun eshik oldida turing."})
            return
        if time.time() - getattr(s, "knock_t", 0) < 2:
            return
        s.knock_t = time.time()
        target = self.room_row(d["to"])
        name = target["name"]
        s.knocks = getattr(s, "knocks", {})
        pend = s.knocks.get(target["id"])
        if pend and time.time() - pend[0] < KNOCK_TTL and pend[1] in self.sessions and self.sessions[pend[1]].authed:
            s.send({"t": "knock_info", "busy": True, "msg": "Siz %s eshigini taqillatgansiz. Xona egasi javob bermaguncha "
                    "qayta taqillatib bo'lmaydi, kuting." % name})
            return
        s.knocks.pop(target["id"], None)
        tx, ty = self.arrival_point(target, s.room)
        self.to_room(d["to"], {"t": "knock", "x": tx, "y": ty, "nick": s.nick})
        if target["id"] == MAIN_ROOM or not target["owner"]:
            s.send({"t": "knock_info", "msg": "Siz %s eshigini taqillatdingiz. Bu umumiy xona, kirish ochiq: Enter bilan kiring." % name})
            return
        if s.uid and target["owner"] == s.uid:
            s.send({"t": "knock_info", "msg": "Bu o'zingizning xonangiz, Enter bilan kiring."})
            return
        owner = next((o for o in self.sessions.values() if o.authed and o.uid == target["owner"]), None)
        if owner is None:
            u = self.db.one("SELECT nick FROM users WHERE id=?", (target["owner"],))
            who = u["nick"] if u else "xona egasi"
            if target["pw"]:
                msg = ("Siz %s eshigini taqillatdingiz. Xona egasi %s hozir serverda yo'q. Parolni bilsangiz, Enter "
                       "bosib parolni yozib kirishingiz mumkin. Bilmasangiz, egasi kelguncha kuting." % (name, who))
            else:
                msg = ("Siz %s eshigini taqillatdingiz. Xona egasi %s hozir serverda yo'q, lekin xona ochiq: Enter "
                       "bilan kirishingiz mumkin." % (name, who))
            s.send({"t": "knock_info", "msg": msg})
            return
        s.knocks[target["id"]] = (time.time(), owner.sid)
        owner.send({"t": "knock_req", "sid": s.sid, "nick": s.nick, "room": target["id"], "room_name": name})
        s.send({"t": "knock_info", "msg": "Siz %s eshigini taqillatdingiz. Xona egasi %s javobini kuting." % (name, owner.nick)})

    async def c_knock_reply(self, s, m):
        k = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        rid = as_int(m.get("room"), 0, 10**9, 0)
        row = self.room_row(rid)
        if not k or not k.authed or not row or not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Taqillatgan odam endi serverda yo'q."})
            return
        pend = getattr(k, "knocks", {}).pop(rid, None)
        if pend is None or time.time() - pend[0] >= KNOCK_TTL:
            s.send({"t": "err", "msg": "Bu so'rov eskirgan."})
            return
        if m.get("accept"):
            k.send({"t": "knock_result", "ok": True, "msg": "%s sizni kiritdi: %s." % (s.nick, row["name"])})
            if k.room != rid:
                self.enter_room(k, rid, via_door=True)
            s.send({"t": "ok", "msg": "%s kiritildi." % k.nick})
        else:
            k.send({"t": "knock_result", "ok": False, "msg": "%s sizni kiritmadi: %s." % (s.nick, row["name"])})
            s.send({"t": "ok", "msg": "%s rad etildi." % k.nick})

    async def c_chat(self, s, m):
        text = clean_text(m.get("text"), 500)
        if not text:
            return
        if self.denied(s, "text"):
            s.send({"t": "err", "msg": "Bu xonada sizga matn yozish cheklangan."})
            return
        if not self.chat_ok(s):
            return
        self.to_room(s.room, {"t": "chat", "sid": s.sid, "nick": s.nick, "text": text})

    def chat_ok(self, s):
        now = time.time()
        s.chat_tokens = min(5.0, s.chat_tokens + (now - s.chat_t) * 0.7)
        s.chat_t = now
        if s.chat_tokens < 1:
            s.send({"t": "err", "msg": "Juda tez yozyapsiz."})
            return False
        s.chat_tokens -= 1
        return True

    async def c_pm(self, s, m):
        text = clean_text(m.get("text"), 500)
        sid = as_int(m.get("to"), 0, 10**9, 0)
        to = self.sessions.get(sid)
        c = None if to else next((c for c in self.computers.values() if c.sid == sid), None)
        if not text or not (c or (to and to.authed)) or not self.chat_ok(s):
            return
        if not self.can(s, "pm"):
            s.send({"t": "err", "msg": "Sizga shaxsiy xabar yuborish huquqi berilmagan."})
            return
        if c:
            self.comp_pm(s, c, text)
            return
        to.send({"t": "pm", "sid": s.sid, "nick": s.nick, "text": text})
        s.send({"t": "pm_sent", "to": to.nick})

    def comp_pm(self, s, c, text):
        """A private message to the room computer is a command, from any place of its room."""
        def reply(txt):
            s.send({"t": "pm", "sid": c.sid, "nick": "Kompyuter", "text": txt})
        s.send({"t": "pm_sent", "to": "Kompyuter"})
        if s.room != c.rid:
            reply("Men boshqa xonadaman. Buyruq berish uchun avval shu xonaga kiring")
        elif not self.can(s, "computer"):
            reply("Sizga kompyuterni ishlatish huquqi berilmagan")
        else:
            self.spawn(self.comp_run(s, c, text, reply))

    async def c_online(self, s, m):
        users = []
        see_all = self.can(s, "see_all")
        for o in self.sessions.values():
            if o.authed:
                if not see_all and o is not s and (o.room != s.room or o.roof != s.roof):
                    continue
                r = self.room_row(o.room) if o.room else None
                d = o.pub()
                d["room_name"] = r["name"] if r else ("Tom" if o.roof else "")
                if s.admin:
                    d.update({"ip": o.ip, "version": o.client_version, "since": int(o.connected_at),
                              "kind": "administrator" if o.admin else ("mehmon" if o.guest else ("moderator" if o.mod else "foydalanuvchi"))})
                users.append(d)
        if m.get("bots"):  # clients before 1.8 would count computers as people
            for rid, c in self.computers.items():
                if rid == s.room or (see_all and self.members(rid)):
                    users.append(dict(c.pub(), room_name=c.row()["name"]))
        s.send({"t": "online_list", "users": users, "full": bool(s.admin), "hidden": not see_all})

    async def c_rooms(self, s, m):
        s.send({"t": "rooms", "rooms": [self.room_pub(r) for r in self.db.q("SELECT * FROM rooms ORDER BY id")],
                "for": clean_text(m.get("for"), 20)})

    async def c_stats(self, s, m):
        live = [o for o in self.sessions.values() if o.authed]
        st = {"t": "stats", "users": len(live),
              "rooms": self.db.one("SELECT COUNT(*) c FROM rooms")["c"],
              "uptime": int(time.time() - self.started), "version": VERSION,
              "media": sum(1 for o in self.sessions.values() if o.media_on),
              "served": self.served, "peak": self.peak,
              "accounts": self.db.one("SELECT COUNT(*) c FROM users")["c"],
              "server_name": self.settings.get("server_name", "")}
        if s.admin:
            st["rx_kb"] = (self.gone_in + sum(o.bytes_in for o in self.sessions.values())) // 1024
            st["tx_kb"] = (self.gone_out + sum(o.bytes_out for o in self.sessions.values())) // 1024
        s.send(st)

    async def c_media(self, s, m):
        if s.room is None:
            return
        row = self.room_row(s.room)
        on = bool(m.get("on"))
        if on and not self.can(s, "media"):
            s.send({"t": "err", "msg": "Sizga media translyatsiya huquqi berilmagan."})
            s.send({"t": "media_denied"})
            return
        if on and row["media"] == "none" and not s.admin:
            s.send({"t": "err", "msg": "Bu xonada media translyatsiya taqiqlangan."})
            s.send({"t": "media_denied"})
            return
        if on and row["media"] == "owner" and not self.can_manage(s, row):
            s.send({"t": "err", "msg": "Bu xonada faqat xona egasi translyatsiya qila oladi."})
            s.send({"t": "media_denied"})
            return
        if on and self.denied(s, "media"):
            s.send({"t": "err", "msg": "Bu xonada sizga media translyatsiya cheklangan."})
            s.send({"t": "media_denied"})
            return
        s.media_on = on
        s.media_title = clean_text(m.get("title"), 120) if on else ""
        s.media_spk = self.clean_spk(row, m.get("spk")) if on else []
        self.to_room(s.room, {"t": "media", "sid": s.sid, "nick": s.nick, "on": on, "title": s.media_title,
                              "spk": s.media_spk})

    def validate_room(self, s, m, old=None):
        name = clean_text(m.get("name"), 40)
        if len(name) < 2:
            return None, "Xona nomi kamida 2 harf bo'lsin."
        r = {
            "name": name,
            "descr": clean_text(m.get("descr"), 200),
            "width": as_int(m.get("width"), 5, 60, 12),
            "height": as_int(m.get("height"), 5, 60, 10),
            "floor": m.get("floor") if m.get("floor") in FLOORS else "gilam",
            "bg_vol": as_int(m.get("bg_vol"), 0, 100, 40),
            "quality": m.get("quality") if m.get("quality") in QUALITIES else DEFAULT_QUALITY,
            "max_users": as_int(m.get("max_users"), 2, 200, 50),
            "media": m.get("media") if m.get("media") in MEDIA_POLICY else "all",
        }
        kind = m.get("bg_kind")
        if kind == "file":
            fid = clean_text(m.get("bg_file"), 40)
            b = self.db.one("SELECT * FROM bgfiles WHERE id=?", (fid,))
            if not b or (b["owner"] != s.uid and not s.admin and not (old and old["bg_file"] == fid)):
                return None, "Fon fayli topilmadi."
            r["bg_kind"], r["bg_name"], r["bg_file"] = "file", clean_text(b["name"], 80), fid
        else:
            nm = m.get("bg_name") if m.get("bg_name") in BG_LIB else "yoq"
            r["bg_kind"], r["bg_name"], r["bg_file"] = "lib", nm, ""
        return r, None

    async def c_create_room(self, s, m):
        if s.guest or not s.uid:
            s.send({"t": "err", "msg": "Xona yaratish uchun ro'yxatdan o'ting."})
            return
        if s.room is None:
            return
        outer = self.room_row(s.room)
        if outer["id"] != MAIN_ROOM:
            if vtuple(s.client_version) < (1, 7, 0):
                outer = self.room_row(MAIN_ROOM)  # the old program does not know rooms inside rooms
            elif not self.is_owner(s, outer):
                s.send({"t": "err", "msg": "Bu yerda faqat xona egasi yoki administrator xona ocha oladi."})
                return
            elif len(self.ancestors(outer)) >= MAX_DEPTH:
                s.send({"t": "err", "msg": "Xonalar ichma-ich %d qavatgacha ochiladi." % MAX_DEPTH})
                return
        if not self.can(s, "create_room") and not self.can(s, "manage_rooms"):
            s.send({"t": "err", "msg": "Sizga xona yaratish huquqi berilmagan."})
            return
        n = self.db.one("SELECT COUNT(*) c FROM rooms WHERE owner=?", (s.uid,))["c"]
        lim = s.limits.get("max_rooms")
        lim = as_int(self.settings.get("max_rooms"), 0, 100, MAX_ROOMS_PER_USER) if lim in (None, "") else int(lim)
        if n >= lim and not self.can(s, "manage_rooms"):
            s.send({"t": "err", "msg": f"Siz ko'pi bilan {lim} ta xona yarata olasiz."})
            return
        r, err = self.validate_room(s, m)
        if err:
            s.send({"t": "err", "msg": err})
            return
        slot = self.free_door_slot(outer)
        if not slot:
            s.send({"t": "err", "msg": "%s xonasida eshik uchun bo'sh joy qolmadi. Avval xonani kattalashtiring." % outer["name"]})
            return
        pw = m.get("pw") if isinstance(m.get("pw"), str) else ""
        pwh = hash_pw(pw[:64]) if pw else ""
        rid = self.db.new_id("rooms")
        self.db.x("""INSERT INTO rooms(id,parent,name,descr,owner,width,height,floor,bg_kind,bg_name,bg_file,bg_vol,
            quality,pw,max_users,media,door_x,door_y,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (rid, outer["id"], r["name"], r["descr"], s.uid, r["width"], r["height"], r["floor"], r["bg_kind"],
                         r["bg_name"], r["bg_file"], r["bg_vol"], r["quality"], pwh, r["max_users"],
                         r["media"], slot[0], slot[1], time.time()))
        self.db.x("UPDATE rooms SET comp_on=?, comp_access=? WHERE id=?",
                  (int(bool(m.get("comp_on", True))),
                   m.get("comp_access") if m.get("comp_access") in ("all", "members", "mods") else "all", rid))
        self.refresh(outer["id"])
        where = "" if outer["id"] == MAIN_ROOM else ", %s ichida" % outer["name"]
        self.to_all({"t": "sys", "text": f"{s.nick} yangi xona ochdi: {r['name']}{where}"})
        s.send({"t": "room_created", "id": rid})
        self.enter_room(s, rid, via_door=True)

    def refresh(self, rid):
        row = self.room_row(rid)
        if row:
            self.to_room(rid, {"t": "room_update", "room": self.room_pub(row)})
        self.refresh_roof()

    def refresh_roof(self):
        """Hatches and the number of people under them, for those standing on the roof."""
        up = [o for o in self.sessions.values() if o.authed and o.roof]
        if up:
            msg = {"t": "room_update", "room": self.roof_pub()}
            for o in up:
                o.send(msg)

    def refresh_main(self):
        self.refresh(MAIN_ROOM)

    async def c_edit_room(self, s, m):
        rid = as_int(m.get("id"), 0, 10**9, 0)
        old = self.room_row(rid)
        if not old or not self.can_manage(s, old):
            s.send({"t": "err", "msg": "Bu xonani o'zgartirishga huquqingiz yo'q."})
            return
        r, err = self.validate_room(s, m, old)
        if err:
            s.send({"t": "err", "msg": err})
            return
        if rid == MAIN_ROOM:
            r["width"] = max(r["width"], old["width"])
            r["height"] = max(r["height"], old["height"])
        doors = self.refit_doors(old, r["width"], r["height"])
        if doors is None:
            s.send({"t": "err", "msg": "Bu o'lchamda ichki xonalarning eshiklariga joy yetmaydi. Kattaroq o'lcham yozing."})
            return
        pw = m.get("pw")
        pwh = old["pw"]
        if isinstance(pw, str) and pw == "\x00clear":
            pwh = ""
        elif isinstance(pw, str) and pw:
            pwh = hash_pw(pw[:64])
        owner_login = clean_text(m.get("owner_login"), 32).lower()
        if owner_login and rid != MAIN_ROOM and s.admin:
            nu = self.db.one("SELECT id,nick FROM users WHERE login=?", (owner_login,))
            if not nu:
                s.send({"t": "err", "msg": "Yangi ega uchun bunday login topilmadi: %s" % owner_login})
                return
            if nu["id"] != old["owner"]:
                self.db.x("UPDATE rooms SET owner=? WHERE id=?", (nu["id"], rid))
                self.alog(s, "xona egasini almashtirdi", old["name"], "yangi ega " + nu["nick"])
        self.db.x("""UPDATE rooms SET name=?,descr=?,width=?,height=?,floor=?,bg_kind=?,bg_name=?,bg_file=?,
            bg_vol=?,quality=?,pw=?,max_users=?,media=? WHERE id=?""",
                  (r["name"], r["descr"], r["width"], r["height"], r["floor"], r["bg_kind"], r["bg_name"],
                   r["bg_file"], r["bg_vol"], r["quality"], pwh, r["max_users"], r["media"], rid))
        for k, (dx, dy) in doors.items():
            self.db.x("UPDATE rooms SET door_x=?, door_y=? WHERE id=?", (dx, dy, k))
        self.open_doors = None
        row = self.room_row(rid)
        for u in self.members(rid):
            moved = False
            if u.x >= row["width"]:
                u.x, moved = row["width"] - 1, True
            if u.y >= row["height"]:
                u.y, moved = row["height"] - 1, True
            if moved:
                self.to_room(rid, {"t": "move", "sid": u.sid, "x": u.x, "y": u.y, "z": u.z}, exclude=u)
                u.send({"t": "placed", "x": u.x, "y": u.y, "z": u.z, "msg": "Xona kichraydi, siz %d.%d ga surildingiz." % (u.x, u.y)})
        if "comp_on" in m or "comp_access" in m:
            await self.c_comp_set(s, {"room": rid, "on": m.get("comp_on", row["comp_on"]), "access": m.get("comp_access")})
            row = self.room_row(rid)
        c = self.computers.get(rid)
        if c:
            c.rate = c.bitrate()
        self.to_room(rid, {"t": "room_update", "room": self.room_pub(row)})
        if c:
            cx, cy = c.xy()  # a resized room may move the computer: everybody must know its new place
            self.to_room(rid, {"t": "move", "sid": c.sid, "x": cx, "y": cy, "z": 0})
            c.push_state()
        if rid != MAIN_ROOM:
            self.refresh(self.parent_of(row))
        for k in doors:
            self.refresh(k)
        s.send({"t": "ok", "msg": "Xona sozlamalari saqlandi."})

    async def c_delete_room(self, s, m):
        rid = as_int(m.get("id"), 0, 10**9, 0)
        row = self.room_row(rid)
        if not row or rid == MAIN_ROOM or not self.can_delete(s, row):
            s.send({"t": "err", "msg": "Bu xonani o'chirib bo'lmaydi."})
            return
        n = len(self.descendants(rid))
        if m.get("ask"):
            s.send({"t": "delete_ask", "id": rid, "name": row["name"], "inner": n, "files": self.file_count(rid)})
            return
        self.delete_tree(rid)
        self.alog(s, "xonani o'chirdi", row["name"], "ichidagi %d ta xona bilan" % n if n else "")
        s.send({"t": "ok", "msg": "Xona o'chirildi." if not n else "Xona va uning ichidagi %d ta xona o'chirildi." % n})

    def delete_tree(self, rid):
        """Deletes a room with every room inside it; the people go to the room outside."""
        row = self.room_row(rid)
        if not row or rid == MAIN_ROOM:
            return
        outer = self.parent_of(row)
        ids = [rid] + self.descendants(rid)
        for k in ids:
            for u in self.members(k):
                to = outer if outer == MAIN_ROOM or not self.room_banned(u, outer) else MAIN_ROOM
                u.send({"t": "sys", "text": "Xona o'chirildi, %s xonasiga o'tkazildingiz." % self.room_row(to)["name"]})
                self.enter_room(u, to, via_door=True)
        for k in reversed(ids):
            for f in self.db.q("SELECT id FROM files WHERE room=?", (k,)):
                try:
                    os.remove(os.path.join(DATA, "files", f["id"]))
                except OSError:
                    pass
            self.db.x("DELETE FROM files WHERE room=?", (k,))
            self.db.x("DELETE FROM rooms WHERE id=?", (k,))
            self.drop_computer(k)
            self.db.x("DELETE FROM room_mods WHERE room=?", (k,))
            self.db.x("DELETE FROM room_bans WHERE room=?", (k,))
            self.db.x("UPDATE users SET last_room=?, last_x=-1, last_y=-1, last_pw='' WHERE last_room=?", (outer, k))
            self.db.x("UPDATE users SET default_room=0 WHERE default_room=?", (k,))
            self.room_deny.pop(k, None)
            for key in [q for q in self.deny_mem if q[0] == k]:
                del self.deny_mem[key]
            for rooms in self.seen.values():
                rooms.pop(k, None)
        self.open_doors = None
        self.refresh(outer)

    async def c_kick(self, s, m):
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        if not o or not o.authed or o is s:
            return
        if o.admin and not s.admin:
            s.send({"t": "err", "msg": "Administratorni chiqarib bo'lmaydi."})
            return
        if m.get("server"):
            if not self.can(s, "kick"):
                s.send({"t": "err", "msg": "Serverdan chiqarish huquqingiz yo'q."})
                return
            o.send({"t": "kicked", "msg": "%s sizni serverdan chiqardi." % s.nick})
            await self.drop(o)
            self.alog(s, "serverdan chiqardi", o.nick)
            s.send({"t": "ok", "msg": f"{o.nick} serverdan chiqarildi."})
            return
        row = self.room_row(o.room)
        if not self.can_moderate(s, row):
            s.send({"t": "err", "msg": "Bu xonadan chiqarishga huquqingiz yo'q: xona egasi, moderator yoki admin kerak."})
            return
        if self.can_manage(o, row) and not s.admin:
            s.send({"t": "err", "msg": "Xona egasini chiqarib bo'lmaydi."})
            return
        if o.room == MAIN_ROOM:
            s.send({"t": "err", "msg": "Asosiy xonadan chiqarib bo'lmaydi. Serverdan chiqarish: Ctrl+Alt+K."})
            return
        o.send({"t": "sys", "text": f"{s.nick} sizni xonadan chiqardi."})
        self.to_room(o.room, {"t": "sys", "text": f"{s.nick} {o.nick} ni xonadan chiqardi."}, exclude=o)
        self.enter_room(o, self.outer_room(o, row), via_door=True)
        s.send({"t": "ok", "msg": f"{o.nick} xonadan chiqarildi."})

    async def c_ban(self, s, m):
        if not self.can(s, "ban"):
            s.send({"t": "err", "msg": "Serverda bloklash huquqingiz yo'q."})
            return
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        if not o or o is s:
            return
        if o.admin:
            s.send({"t": "err", "msg": "Administratorni bloklab bo'lmaydi. Avval uning admin huquqini oling."})
            return
        what = m.get("what") if m.get("what") in ("account", "ip", "both") else "account"
        if not o.uid:
            what = "ip"
        await self.apply_ban(s, o.uid if what != "ip" else None, o.ip if what != "account" else None, o.nick,
                             as_int(m.get("dur"), 0, 10**9, 7 * 86400), clean_text(m.get("reason"), 200))

    async def c_make_admin(self, s, m):
        if not s.admin:
            s.send({"t": "err", "msg": "Administrator tayinlash faqat administratorga mumkin."})
            return
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        if not o or not o.uid:
            s.send({"t": "err", "msg": "Faqat ro'yxatdan o'tgan odam admin bo'la oladi."})
            return
        if o.admin:
            err = self.protect(s, o.uid, demote=True)
            if err:
                s.send({"t": "err", "msg": err})
                return
        on = not o.admin
        self.set_admin(s, o.uid, on)
        s.send({"t": "ok", "msg": f"{o.nick}: admin {'qilindi' if on else 'huquqi olindi'}."})


    # ---------- rights, accounts, bans, settings (TeamTalk-style administration) ----------
    def can(self, s, right):
        return bool(s.admin or right in s.rights)

    def row_rights(self, row):
        if row["admin"]:
            return set(RIGHTS)
        if row["rights"] is not None and row["rights"] != "":
            try:
                return {r for r in json.loads(row["rights"]) if r in RIGHTS}
            except ValueError:
                pass
        return {r for r in self.settings.get("user_rights", USER_RIGHTS) if r in RIGHTS}

    def load_rights(self, s):
        s.limits = {}
        s.root = False
        if s.admin:
            s.rights = set(RIGHTS)
        elif s.guest or not s.uid:
            s.rights = {r for r in self.settings.get("guest_rights", GUEST_RIGHTS) if r in RIGHTS}
        else:
            row = self.db.one("SELECT * FROM users WHERE id=?", (s.uid,))
            s.rights = self.row_rights(row) if row else set()
        if s.uid:
            row = self.db.one("SELECT limits, root FROM users WHERE id=?", (s.uid,))
            if row:
                s.root = bool(row["root"])
                try:
                    s.limits = json.loads(row["limits"]) if row["limits"] else {}
                except ValueError:
                    s.limits = {}

    def push_rights(self, o):
        o.send({"t": "rights", "admin": o.admin, "rights": sorted(o.rights), "root": o.root})

    def flood_ok(self, s):
        if s.admin:
            return True
        lim = s.limits.get("flood")
        if not lim:
            return True
        try:
            n, sec = int(lim[0]), float(lim[1])
        except (TypeError, ValueError, IndexError):
            return True
        now = time.time()
        while s.flood and now - s.flood[0] > sec:
            s.flood.popleft()
        if len(s.flood) >= n:
            if now - getattr(s, "flood_warn", 0) > 3:
                s.flood_warn = now
                s.send({"t": "err", "msg": "Juda tez. Biroz kuting: %d soniyada ko'pi bilan %d ta buyruq." % (int(sec), n)})
            return False
        s.flood.append(now)
        return True

    @staticmethod
    def fmt_time(ts):
        return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts + 5 * 3600))

    def ban_text(self, until, reason):
        when = "muddatsiz" if until >= FOREVER - 1 else "%s gacha" % self.fmt_time(until)
        return "Siz bloklangansiz, %s.%s" % (when, (" Sabab: " + reason) if reason else "")

    def nick_taken(self, nick, uid=None):
        n = nick.casefold()
        if n == "kompyuter":
            return True
        return any(r["nick"].casefold() == n and r["id"] != uid for r in self.db.q("SELECT id,nick FROM users"))

    def enter_first(self, s):
        """Puts a person back where they were last time: the same room and the same square."""
        if s.want_roof and self.roof_on():
            self.enter_roof(s, initial=True)
            return
        rid, x, y, known, why, ask = 0, -1, -1, False, "", None
        if s.uid:
            u = self.db.one("SELECT default_room,last_room,last_x,last_y,last_pw FROM users WHERE id=?", (s.uid,))
            if u and u["last_room"]:
                rid, x, y = u["last_room"], u["last_x"], u["last_y"]
                row = self.room_row(rid)
                known = bool(row) and (u["last_pw"] or "") == (row["pw"] or "")
            elif u and u["default_room"]:
                rid, known = u["default_room"], True
        elif s.place:
            rid = as_int(s.place.get("room"), 0, 10**9, 0)
            x, y = as_int(s.place.get("x"), -1, 1000, -1), as_int(s.place.get("y"), -1, 1000, -1)
            row = self.room_row(rid)
            known = bool(row) and hmac.compare_digest(str(s.place.get("ticket")).encode(), self.ticket(row).encode())
        row = self.room_row(rid) if rid else None
        if rid and not row:
            why = self.main_left("Oldingi xonangiz o'chirilgan, Shams xonasidasiz.",
                                 "Oldingi xonangiz o'chirilgan, siz asosiy xonadasiz (%s).")
        elif row and rid != MAIN_ROOM and not self.can_manage(s, row):
            closed = [a for a in [row] + self.ancestors(row) if a["id"] != MAIN_ROOM and self.room_banned(s, a["id"])]
            if closed:
                why = self.main_left("%s xonasidan bloklangansiz, Shams xonasidasiz.",
                                     "%s xonasidan bloklangansiz, siz asosiy xonadasiz (%s).", closed[0]["name"])
            elif len(self.members(rid)) >= row["max_users"]:
                why = self.main_left("%s xonasi to'la, Shams xonasidasiz.", "%s xonasi to'la, siz asosiy xonadasiz (%s).",
                                     row["name"])
            elif not known and any(a["pw"] for a in [row] + self.ancestors(row)):
                why = self.main_left("%s xonasiga kirish uchun parol kerak, hozircha Shams xonasidasiz.",
                                     "%s xonasiga kirish uchun parol kerak, hozircha asosiy xonadasiz (%s).", row["name"])
                ask = row if row["pw"] else None
        if not row or why:
            rid, x, y = MAIN_ROOM, -1, -1
        self.enter_room(s, rid, via_door=True, initial=True, pos=(x, y))
        if why:
            s.send({"t": "sys", "text": why})
        if ask:
            s.send({"t": "need_pw", "room": ask["id"], "name": ask["name"]})

    def send_motd(self, s):
        name = self.settings.get("server_name", "") or "Shams Talk"
        text = self.settings.get("motd", "") or ""
        if text:
            now = time.gmtime(time.time() + 5 * 3600)
            subs = {"nik": s.nick, "onlayn": str(sum(1 for o in self.sessions.values() if o.authed)),
                    "server": name, "sana": time.strftime("%Y-%m-%d", now), "vaqt": time.strftime("%H:%M", now)}
            # one pass, so a nick or a server name with %...% in it is left as written
            text = MOTD_RX.sub(lambda mm: subs[MOTD_WORDS[mm.group(1).lower()]], text)
        s.send({"t": "motd", "name": name, "text": text})

    def alog(self, s, action, target="", details=""):
        who = s.nick if s else "server"
        self.db.x("INSERT INTO admin_log(ts,who,action,target,details) VALUES(?,?,?,?,?)",
                  (time.time(), who, action, target, details))
        self.db.x("DELETE FROM admin_log WHERE id <= (SELECT MAX(id) FROM admin_log) - 2000")

    def online_of(self, uid):
        return [o for o in self.sessions.values() if o.authed and o.uid == uid]

    def protect(self, s, uid, demote=False, delete=False):
        row = self.db.one("SELECT * FROM users WHERE id=?", (uid,))
        if not row:
            return "Bunday akkaunt yo'q."
        if row["root"] and s.uid != uid:
            return "Bu bosh administrator. Uni faqat o'zi o'zgartira oladi."
        if s.uid == uid and (demote or delete):
            return "O'zingizni o'chira olmaysiz va o'zingizdan administrator huquqini ola olmaysiz."
        if (demote or delete) and row["admin"]:
            if self.db.one("SELECT COUNT(*) c FROM users WHERE admin=1 AND disabled=0")["c"] <= 1:
                return "Bu oxirgi administrator. Avval boshqa administrator tayinlang."
        return None

    def set_admin(self, s, uid, on):
        row = self.db.one("SELECT nick FROM users WHERE id=?", (uid,))
        self.db.x("UPDATE users SET admin=? WHERE id=?", (int(on), uid))
        for o in self.online_of(uid):
            o.admin = on
            self.load_rights(o)
            if o.room is not None:
                o.mod = bool(self.can_manage(o, self.room_row(o.room)) or self.is_room_mod(o, o.room))
            o.send({"t": "admin", "on": on})
            self.push_rights(o)
        if on:
            self.to_all({"t": "admin_new", "nick": row["nick"] if row else "", "by": s.nick if s else ""})
        self.alog(s, "administrator qildi" if on else "administratorlikdan oldi", row["nick"] if row else str(uid))

    async def apply_ban(self, s, uid, ip, nick, dur, reason):
        now = time.time()
        until = FOREVER if not dur else now + dur
        if uid:
            row = self.db.one("SELECT * FROM users WHERE id=?", (uid,))
            if not row:
                s.send({"t": "err", "msg": "Bunday akkaunt yo'q."})
                return
            if row["admin"]:
                s.send({"t": "err", "msg": "Administratorni bloklab bo'lmaydi. Avval uning admin huquqini oling."})
                return
            nick = nick or row["nick"]
            self.db.x("UPDATE users SET banned=1, ban_until=?, ban_reason=?, ban_by=? WHERE id=?",
                      (until, reason, s.nick, uid))
        if ip:
            self.db.x("INSERT OR REPLACE INTO ipbans(ip,until,reason,by,nick,ts) VALUES(?,?,?,?,?,?)",
                      (ip, until, reason, s.nick, nick, now))
        text = self.ban_text(until, reason)
        for o in list(self.sessions.values()):
            if o.authed and not o.admin and ((uid and o.uid == uid) or (ip and o.ip == ip)):
                o.send({"t": "kicked", "msg": text})
                await self.drop(o)
        when = "muddatsiz" if until >= FOREVER - 1 else self.fmt_time(until) + " gacha"
        self.alog(s, "blokladi", nick, "%s%s, %s%s" % ("akkaunt" if uid else "", " va IP" if uid and ip else ("IP " + ip if ip else ""),
                                                       when, (", sabab: " + reason) if reason else ""))
        s.send({"t": "ok", "msg": "%s bloklandi, %s." % (nick, when)})

    def unban_id(self, s, bid):
        bid = clean_text(bid, 64)
        if bid.startswith("u"):
            uid = as_int(bid[1:], 0, 10**9, 0)
            row = self.db.one("SELECT nick FROM users WHERE id=?", (uid,))
            self.db.x("UPDATE users SET banned=0, ban_until=0, ban_reason='', ban_by='' WHERE id=?", (uid,))
            self.alog(s, "blokdan chiqardi", row["nick"] if row else bid)
        elif bid.startswith("i"):
            self.db.x("DELETE FROM ipbans WHERE ip=?", (bid[1:],))
            self.alog(s, "blokdan chiqardi", "IP " + bid[1:])
        elif bid.startswith("f") and "|" in bid:
            ip, login = bid[1:].split("|", 1)
            w = self.conn_wait.pop((ip, login), None)
            self.conn_hist.pop((ip, login), None)
            if w:
                self.alog(s, "kutishni bekor qildi", w[1], "IP " + ip)

    # ---------- hearing a room through its open door ----------
    def media_points(self, rid, ids):
        """Where a broadcast sounds from in its room; None = straight to the ears, the same everywhere."""
        if not ids:
            return None
        cache = getattr(self, "spk_cache", None)
        if cache is None or cache[0] < time.time() - 1:
            cache = self.spk_cache = (time.time(), {})
        if rid not in cache[1]:
            row = self.room_row(rid)
            cache[1][rid] = {k["id"]: (k["x"], k["y"]) for k in self.room_speakers(row)} if row else {}
        return [cache[1][rid][i] for i in ids if i in cache[1][rid]]

    def door_links(self, rid):
        """Open doors of a room: (door's room, my side x, y, other room, its side x, y)."""
        od = getattr(self, "open_doors", None)
        if od is None:
            od = self.open_doors = collections.defaultdict(list)
            for r in self.db.q("SELECT id,parent,width,door_x,door_y FROM rooms WHERE door_open=1 AND id<>?", (MAIN_ROOM,)):
                p, inn, out = r["parent"] or MAIN_ROOM, (r["width"] // 2, 0), (r["door_x"], r["door_y"])
                od[r["id"]].append((r["id"],) + inn + (p,) + out)
                od[p].append((r["id"],) + out + (r["id"],) + inn)
        return od.get(rid, ())

    def wall_relay(self, rid, sid, nick, out, points):
        """Sound passes an open door both ways, but only this one door: not on into a third room."""
        if len(out) < 6:
            return
        st = {0: 3, 1: 4}.get(out[4])
        if st is None:
            return
        for door, mx, my, other, ox, oy in self.door_links(rid):
            if points is None:
                g = 1.0
            else:
                d = min((max(abs(x - mx), abs(y - my)) for x, y in points), default=99)
                g = 1.0 - d / WALL_SRC
            if g <= 0:
                continue
            g = round(g, 1) or 0.1
            pkt = None
            for r in self.members(other):
                if r.sid == sid or max(abs(r.x - ox), abs(r.y - oy)) > WALL_HEAR:
                    continue
                if pkt is None:
                    pkt = out[:4] + bytes([st]) + out[5:]
                if r.wall_known.get((sid, st)) != (rid, door, g):
                    r.wall_known[(sid, st)] = (rid, door, g)
                    src = self.sessions.get(sid)
                    r.send({"t": "wall_src", "sid": sid, "nick": nick, "account": src.login if src else "", "bot": src is None, "room": rid, "door": door, "x": ox, "y": oy,
                            "g": g, "stream": st})
                if r.udp_addr and not r.tcp_audio and self.udp:
                    self.udp.send_audio(r, pkt)
                else:
                    r.send_frame(2, pkt)

    async def c_door_open(self, s, m):
        if s.room is None:
            return
        _, d = self.door_at(s)
        if d and not d.get("exit"):
            rid = d["to"]
        elif s.room != MAIN_ROOM:
            rid = s.room
        else:
            s.send({"t": "err", "msg": "Eshikni ochish uchun xonangiz eshigi oldida turing yoki xonangiz ichida bo'ling."})
            return
        row = self.room_row(rid)
        if not row or rid == MAIN_ROOM:
            return
        if not self.is_owner(s, row):
            s.send({"t": "err", "msg": "Eshikni faqat xona egasi yoki administrator ochadi."})
            return
        on = not row["door_open"]
        outer = self.parent_of(row)
        self.db.x("UPDATE rooms SET door_open=? WHERE id=?", (int(on), rid))
        self.open_doors = None
        if not on:
            for r in self.members(outer) + self.members(rid):
                r.wall_known = {k: v for k, v in r.wall_known.items() if v[1] != rid}
        row = self.room_row(rid)
        msg = {"t": "door_state", "room": rid, "name": row["name"], "open": on, "nick": s.nick,
               "outer": self.room_row(outer)["name"]}
        self.to_room(outer, dict(msg, x=row["door_x"], y=row["door_y"]))
        self.to_room(rid, dict(msg, x=row["width"] // 2, y=0))
        self.refresh(outer)
        self.refresh(rid)
        self.alog(s, "eshikni ochdi" if on else "eshikni yopdi", row["name"])

    async def c_route(self, s, m):
        """The rooms a person walks through to reach another room: [next, ..., target]."""
        a, b = self.room_row(s.room) if s.room else None, self.room_row(as_int(m.get("room"), 0, 10**9, 0))
        if s.roof and b:
            top = self.top_room(b)
            s.send({"t": "route", "room": b["id"], "path": [top["id"]] if top else [MAIN_ROOM]})
            return
        if not a or not b:
            return
        up = [a["id"]] + [r["id"] for r in self.ancestors(a)]
        down = [b["id"]] + [r["id"] for r in self.ancestors(b)]
        meet = next((i for i in up if i in down), MAIN_ROOM)
        path = up[1:up.index(meet) + 1] + list(reversed(down[:down.index(meet)]))
        s.send({"t": "route", "room": b["id"], "path": path})

    # ---------- accounts ----------
    def acc_kind(self, row):
        return "disabled" if row["disabled"] else ("admin" if row["admin"] else "user")

    async def c_acc_list(self, s, m):
        if not s.admin:
            s.send({"t": "err", "msg": "Akkauntlar faqat administratorga ko'rinadi."})
            return
        online = {}
        for o in self.sessions.values():
            if o.authed and o.uid:
                r = self.room_row(o.room) if o.room else None
                online[o.uid] = r["name"] if r else "serverda"
        now = time.time()
        users = []
        for r in self.db.q("SELECT * FROM users ORDER BY login"):
            banned = bool(r["banned"]) and not (r["ban_until"] and r["ban_until"] < now)
            users.append({"id": r["id"], "login": r["login"], "nick": r["nick"], "type": self.acc_kind(r),
                          "root": bool(r["root"]), "online": online.get(r["id"], ""), "last": r["last_login"] or 0,
                          "banned": banned, "until": (r["ban_until"] or FOREVER) if banned else 0, "note": r["note"] or ""})
        s.send({"t": "acc_list", "users": users, "rights": RIGHTS,
                "defaults": sorted(self.settings.get("user_rights", USER_RIGHTS))})

    async def c_acc_get(self, s, m):
        if not s.admin:
            return
        aid = as_int(m.get("id"), -2, 10**9, 0)
        rooms = [{"id": r["id"], "name": r["name"]} for r in self.db.q("SELECT id,name FROM rooms ORDER BY id")]
        base = {"t": "acc", "id": aid, "rooms": rooms, "all_rights": RIGHTS}
        if aid == -1:
            s.send(dict(base, special="guest", rights=sorted(self.settings.get("guest_rights", GUEST_RIGHTS)),
                        allowed=bool(self.settings.get("guest_allowed", 1))))
            return
        if aid == -2:
            s.send(dict(base, special="defaults", rights=sorted(self.settings.get("user_rights", USER_RIGHTS)),
                        allowed=bool(self.settings.get("reg_open", 1)),
                        max_rooms=as_int(self.settings.get("max_rooms"), 0, 100, MAX_ROOMS_PER_USER)))
            return
        row = self.db.one("SELECT * FROM users WHERE id=?", (aid,))
        if not row:
            s.send({"t": "err", "msg": "Bunday akkaunt yo'q."})
            return
        try:
            limits = json.loads(row["limits"]) if row["limits"] else {}
        except ValueError:
            limits = {}
        automod = [r["room"] for r in self.db.q("SELECT room FROM room_mods WHERE uid=?", (aid,))]
        now = time.time()
        banned = bool(row["banned"]) and not (row["ban_until"] and row["ban_until"] < now)
        s.send(dict(base, special="", login=row["login"], nick=row["nick"], type=self.acc_kind(row), root=bool(row["root"]),
                    note=row["note"] or "", default_room=row["default_room"] or 0, rights=sorted(self.row_rights(row)),
                    limits=limits, automod=automod, banned=banned, until=(row["ban_until"] or FOREVER) if banned else 0,
                    reason=row["ban_reason"] or "", ban_by=row["ban_by"] or "", last=row["last_login"] or 0,
                    created=row["created"] or 0, online=bool(self.online_of(aid)),
                    owned=self.db.one("SELECT COUNT(*) c FROM rooms WHERE owner=?", (aid,))["c"]))

    def save_setting(self, k, v):
        self.settings[k] = v
        self.db.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, json.dumps(v, ensure_ascii=False)))

    async def c_acc_save(self, s, m):
        if not s.admin:
            s.send({"t": "err", "msg": "Akkauntlarni faqat administrator o'zgartira oladi."})
            return
        aid = as_int(m.get("id"), -2, 10**9, 0)
        rights = [r for r in (m.get("rights") or []) if r in RIGHTS] if isinstance(m.get("rights"), list) else None
        if aid in (-1, -2):
            key = "guest_rights" if aid == -1 else "user_rights"
            if rights is not None:
                self.save_setting(key, sorted(set(rights) - {"server_config"}) if aid == -1 else sorted(set(rights)))
            if "allowed" in m:
                self.save_setting("guest_allowed" if aid == -1 else "reg_open", int(bool(m.get("allowed"))))
            if aid == -2 and "max_rooms" in m:
                self.save_setting("max_rooms", as_int(m.get("max_rooms"), 0, 100, MAX_ROOMS_PER_USER))
            for o in self.sessions.values():
                if o.authed and not o.admin and ((aid == -1 and o.guest) or (aid == -2 and o.uid)):
                    before = set(o.rights)
                    self.load_rights(o)
                    if o.rights != before:
                        self.push_rights(o)
            self.alog(s, "standart huquqlarni o'zgartirdi", "mehmonlar" if aid == -1 else "yangi foydalanuvchilar",
                      ", ".join(rights or []))
            s.send({"t": "acc_saved", "id": aid, "msg": "Saqlandi."})
            return
        if rights is not None and set(rights) == set(self.settings.get("user_rights", USER_RIGHTS)) & set(RIGHTS):
            rights = ""  # the same as the default: keep following the default rights
        kind = m.get("type") if m.get("type") in ("user", "admin", "disabled") else "user"
        nick = clean_text(m.get("nick"), 24)
        pw = m.get("pw") if isinstance(m.get("pw"), str) else ""
        note = clean_text(m.get("note"), 300)
        droom = as_int(m.get("default_room"), 0, 10**9, 0)
        if droom and not self.room_row(droom):
            droom = 0
        limits = {}
        lm = m.get("limits") if isinstance(m.get("limits"), dict) else {}
        fl = lm.get("flood")
        if isinstance(fl, list) and len(fl) == 2:
            limits["flood"] = [as_int(fl[0], 1, 1000, 10), as_int(fl[1], 1, 3600, 60)]
        if lm.get("max_rooms") not in (None, ""):
            limits["max_rooms"] = as_int(lm.get("max_rooms"), 0, 100, MAX_ROOMS_PER_USER)
        if as_int(lm.get("upload_mb"), 0, 10**7, 0):
            limits["upload_mb"] = as_int(lm.get("upload_mb"), 0, 10**7, 0)
        if len(nick) < 2:
            s.send({"t": "err", "msg": "Nik kamida 2 harf bo'lsin."})
            return
        if pw and (len(pw) < 8 or len(pw) > 128):
            s.send({"t": "err", "msg": "Parol kamida 8 belgi bo'lsin."})
            return
        loop = asyncio.get_running_loop()
        if aid == 0:
            login = clean_text(m.get("login"), 32).lower()
            if not LOGIN_RE.match(login) or (LATIN_RE.search(login) and CYR_RE.search(login)):
                s.send({"t": "err", "msg": "Login 3-20 belgi: faqat lotin yoki faqat kirill harflari, raqam va pastki chiziq."})
                return
            if self.db.one("SELECT 1 FROM users WHERE login=?", (login,)):
                s.send({"t": "err", "msg": "Bu login band."})
                return
            if not pw:
                s.send({"t": "err", "msg": "Yangi akkauntga parol yozing (kamida 8 belgi)."})
                return
            h = await loop.run_in_executor(None, hash_pw, pw)
            cur = self.db.x("""INSERT INTO users(id,login,nick,pw,admin,disabled,created,note,rights,limits,default_room)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (self.db.new_id("users"), login, nick, h, int(kind == "admin"), int(kind == "disabled"), time.time(),
                                                note, json.dumps(rights) if rights else ("[]" if rights == [] else None),
                                                json.dumps(limits) if limits else "", droom))
            aid = cur.lastrowid
            self.set_automod(aid, m.get("automod"))
            self.alog(s, "akkaunt qo'shdi", "%s (%s)" % (nick, login), {"admin": "administrator", "disabled": "nofaol"}.get(kind, ""))
            if kind == "admin":
                self.to_all({"t": "admin_new", "nick": nick, "by": s.nick})
            s.send({"t": "acc_saved", "id": aid, "msg": "Akkaunt qo'shildi: %s, login %s." % (nick, login)})
            await self.c_acc_list(s, {})
            return
        row = self.db.one("SELECT * FROM users WHERE id=?", (aid,))
        if not row:
            s.send({"t": "err", "msg": "Bunday akkaunt yo'q."})
            return
        if row["root"] and s.uid != aid:
            s.send({"t": "err", "msg": "Bu bosh administrator. Uni faqat o'zi o'zgartira oladi."})
            return
        was_admin = bool(row["admin"])
        if was_admin and kind != "admin":
            err = self.protect(s, aid, demote=True)
            if err:
                s.send({"t": "err", "msg": err})
                return
        if pw:
            h = await loop.run_in_executor(None, hash_pw, pw)
            self.db.x("UPDATE users SET pw=? WHERE id=?", (h, aid))
        self.db.x("""UPDATE users SET nick=?, admin=?, disabled=?, note=?, rights=?, limits=?, default_room=? WHERE id=?""",
                  (nick, int(kind == "admin"), int(kind == "disabled"), note,
                   (None if rights == "" else json.dumps(rights)) if rights is not None else row["rights"], json.dumps(limits) if limits else "",
                   droom, aid))
        if "automod" in m:
            self.set_automod(aid, m.get("automod"))
        for o in self.online_of(aid):
            if kind == "disabled":
                o.send({"t": "kicked", "msg": "Akkauntingiz administrator tomonidan o'chirildi (nofaol qilindi)."})
                await self.drop(o)
                continue
            if o.nick != nick:
                o.nick = nick
                if o.room is not None:
                    self.to_room(o.room, {"t": "nick", "sid": o.sid, "nick": nick})
            o.admin = kind == "admin"
            before = set(o.rights)
            self.load_rights(o)
            if o.room is not None:
                o.mod = bool(self.can_manage(o, self.room_row(o.room)) or self.is_room_mod(o, o.room))
            if was_admin != o.admin:
                o.send({"t": "admin", "on": o.admin})
            if o.rights != before or was_admin != o.admin:
                self.push_rights(o)
                if o is not s:
                    o.send({"t": "sys", "text": "%s huquqlaringizni o'zgartirdi." % s.nick})
        if kind == "admin" and not was_admin:
            self.to_all({"t": "admin_new", "nick": nick, "by": s.nick})
        changes = []
        if pw:
            changes.append("parol")
        if was_admin != (kind == "admin") or bool(row["disabled"]) != (kind == "disabled"):
            changes.append({"admin": "administrator", "disabled": "nofaol", "user": "oddiy"}[kind])
        if rights and set(rights) != self.row_rights(row):
            changes.append("huquqlar")
        self.alog(s, "akkauntni o'zgartirdi", "%s (%s)" % (nick, row["login"]), ", ".join(changes))
        s.send({"t": "acc_saved", "id": aid, "msg": "Saqlandi: %s." % nick})
        await self.c_acc_list(s, {})

    def set_automod(self, uid, rooms):
        if not isinstance(rooms, list):
            return
        self.db.x("DELETE FROM room_mods WHERE uid=?", (uid,))
        for rid in rooms[:200]:
            rid = as_int(rid, 0, 10**9, 0)
            if rid and self.room_row(rid):
                self.db.x("INSERT OR IGNORE INTO room_mods(room,uid) VALUES(?,?)", (rid, uid))
        for o in self.online_of(uid):
            if o.room is not None:
                o.mod = bool(self.can_manage(o, self.room_row(o.room)) or self.is_room_mod(o, o.room))
                self.to_room(o.room, {"t": "mod", "sid": o.sid, "nick": o.nick, "on": o.mod, "by": ""})

    async def c_acc_delete(self, s, m):
        if not s.admin:
            return
        aid = as_int(m.get("id"), 0, 10**9, 0)
        err = self.protect(s, aid, delete=True)
        if err:
            s.send({"t": "err", "msg": err})
            return
        row = self.db.one("SELECT * FROM users WHERE id=?", (aid,))
        for o in self.online_of(aid):
            o.send({"t": "kicked", "msg": "Akkauntingiz administrator tomonidan o'chirildi."})
            await self.drop(o)
        rooms = list(self.db.q("SELECT id FROM rooms WHERE owner=?", (aid,)))
        if m.get("rooms") == "delete":
            for r in rooms:
                self.delete_tree(r["id"])
        else:
            self.db.x("UPDATE rooms SET owner=? WHERE owner=?", (s.uid, aid))
        self.db.x("DELETE FROM room_mods WHERE uid=?", (aid,))
        self.db.x("DELETE FROM comp_favs WHERE uid=?", (aid,))
        self.db.x("DELETE FROM room_bans WHERE uid=?", (aid,))
        self.db.x("UPDATE files SET uploader_id=NULL WHERE uploader_id=?", (aid,))
        self.db.x("UPDATE bgfiles SET owner=0 WHERE owner=?", (aid,))
        self.db.x("DELETE FROM users WHERE id=?", (aid,))
        self.refresh_main()
        self.alog(s, "akkauntni o'chirdi", "%s (%s)" % (row["nick"], row["login"]),
                  "%d xona %s" % (len(rooms), "o'chirildi" if m.get("rooms") == "delete" else "o'ziga o'tkazildi") if rooms else "")
        s.send({"t": "acc_saved", "id": 0, "msg": "Akkaunt o'chirildi: %s." % row["nick"]})
        await self.c_acc_list(s, {})

    async def c_acc_ban(self, s, m):
        if not self.can(s, "ban"):
            s.send({"t": "err", "msg": "Serverda bloklash huquqingiz yo'q."})
            return
        aid = as_int(m.get("id"), 0, 10**9, 0)
        err = self.protect(s, aid)
        if err:
            s.send({"t": "err", "msg": err})
            return
        what = m.get("what") if m.get("what") in ("account", "both") else "account"
        live = self.online_of(aid)
        ip = live[0].ip if live and what == "both" else None
        await self.apply_ban(s, aid, ip, "", as_int(m.get("dur"), 0, 10**9, 7 * 86400), clean_text(m.get("reason"), 200))
        if s.admin:
            await self.c_acc_list(s, {})

    async def c_acc_unban(self, s, m):
        if not self.can(s, "ban"):
            return
        self.unban_id(s, "u%d" % as_int(m.get("id"), 0, 10**9, 0))
        s.send({"t": "ok", "msg": "Blokdan chiqarildi."})
        if s.admin:
            await self.c_acc_list(s, {})

    # ---------- server settings, log, admin code ----------
    async def c_settings_get(self, s, m):
        st = {"t": "settings", "editable": self.can(s, "server_config"), "version": VERSION, "port": PORT,
              "server_name": self.settings.get("server_name", ""), "motd": self.settings.get("motd", "")}
        if st["editable"]:
            for k in ("max_users", "user_timeout", "reg_open", "guest_allowed", "max_rooms", "login_attempts",
                      "login_block_min", "max_per_ip", "flood_conn_on", "flood_conn_count", "flood_conn_win",
                      "flood_conn_wait", "roof_on", "listed", "comp_file_ttl", "music_access"):
                st[k] = self.settings.get(k)
            st["directory"] = DIRECTORY  # the official server is never put into its own list
            st["listed_state"] = self.listed_state
        s.send(st)

    async def c_settings_set(self, s, m):
        if not self.can(s, "server_config"):
            s.send({"t": "err", "msg": "Server sozlamalarini o'zgartirish huquqingiz yo'q."})
            return
        changed = []
        for k, lo, hi in (("max_users", 1, 10000), ("user_timeout", 20, 3600), ("max_rooms", 0, 100),
                          ("login_attempts", 0, 1000), ("login_block_min", 1, 10000), ("max_per_ip", 0, 1000),
                          ("flood_conn_count", 1, 100), ("flood_conn_win", 1, 3600), ("flood_conn_wait", 1, 3600),
                          ("comp_file_ttl", 0, 2 ** 31 - 1)):
            if k in m:
                v = as_int(m.get(k), lo, hi, self.settings.get(k))
                if v != self.settings.get(k):
                    self.save_setting(k, v)
                    changed.append(k)
        if m.get("music_access") in ("all", "members", "admins") and m["music_access"] != self.settings.get("music_access"):
            self.save_setting("music_access", m["music_access"])
            changed.append("music_access")
        for k in ("reg_open", "guest_allowed", "flood_conn_on", "roof_on", "listed"):
            if k in m and int(bool(m.get(k))) != self.settings.get(k):
                self.save_setting(k, int(bool(m.get(k))))
                changed.append(k)
        if "server_name" in m:
            v = clean_text(m.get("server_name"), 80)
            if v and v != self.settings.get("server_name"):
                self.save_setting("server_name", v)
                changed.append("server_name")
        if "motd" in m:
            v = clean_text(m.get("motd"), 1000)
            if v != self.settings.get("motd"):
                self.save_setting("motd", v)
                changed.append("motd")
        if changed:
            self.alog(s, "server sozlamalarini o'zgartirdi", "", ", ".join(changed))
        s.send({"t": "ok", "msg": "Server sozlamalari saqlandi." if changed else "Hech narsa o'zgarmadi."})

    async def c_admin_log(self, s, m):
        if not s.admin:
            s.send({"t": "err", "msg": "Jurnal faqat administratorga ko'rinadi."})
            return
        rows = [{"ts": r["ts"], "time": self.fmt_time(r["ts"]), "who": r["who"], "action": r["action"],
                 "target": r["target"], "details": r["details"]}
                for r in self.db.q("SELECT * FROM admin_log ORDER BY id DESC LIMIT 1000")]
        s.send({"t": "admin_log", "rows": rows})

    async def c_admin_code_new(self, s, m):
        if not s.admin:
            return
        code = secrets.token_hex(5).upper()
        p = os.path.join(DATA, "admin_code.txt")
        with open(p, "w") as fh:
            fh.write(code + "\n")
        os.chmod(p, 0o600)
        self.alog(s, "yangi admin kodi yaratdi")
        s.send({"t": "admin_code", "code": code})


    # ---------- TeamTalk-style moderation ----------
    async def c_status(self, s, m):
        st = m.get("status") if m.get("status") in STATUSES else "online"
        s.status, s.status_text = st, clean_text(m.get("text"), 80)
        self.to_all({"t": "status", "sid": s.sid, "nick": s.nick, "status": s.status, "text": s.status_text,
                     "room": s.room})

    async def c_op(self, s, m):
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        if not o or not o.authed or o.room is None:
            return
        row = self.room_row(o.room)
        if not self.can_manage(s, row) and not self.can(s, "make_mod"):
            s.send({"t": "err", "msg": "Moderator tayinlash faqat xona egasi va administratorga mumkin."})
            return
        if not o.uid:
            s.send({"t": "err", "msg": "Mehmonni moderator qilib bo'lmaydi, u ro'yxatdan o'tishi kerak."})
            return
        if self.is_room_mod(o, row["id"]):
            self.db.x("DELETE FROM room_mods WHERE room=? AND uid=?", (row["id"], o.uid))
            on = False
        else:
            self.db.x("INSERT OR IGNORE INTO room_mods(room,uid) VALUES(?,?)", (row["id"], o.uid))
            on = True
        o.mod = bool(on or self.can_manage(o, row))
        self.to_room(o.room, {"t": "mod", "sid": o.sid, "nick": o.nick, "on": o.mod, "by": s.nick})
        s.send({"t": "ok", "msg": "%s %s" % (o.nick, "moderator qilindi" if on else "moderatorlikdan olindi")})

    async def c_restrict(self, s, m):
        kind = m.get("kind")
        if kind not in DENY_KINDS:
            return
        names = {"voice": "ovoz", "media": "media translyatsiya", "text": "matn yozish"}
        if m.get("all"):
            row = self.room_row(s.room)
            if not self.can_moderate(s, row):
                s.send({"t": "err", "msg": "Xonada cheklash uchun egasi, moderator yoki admin bo'lish kerak."})
                return
            d = self.room_deny[s.room]
            if kind in d:
                d.discard(kind)
                txt = "%s xonada hamma uchun %s ruxsatini qaytardi." % (s.nick, names[kind])
            else:
                d.add(kind)
                txt = "%s xonada hamma uchun %s cheklovini qo'ydi (moderatorlardan tashqari)." % (s.nick, names[kind])
            self.to_room(s.room, {"t": "deny_all", "kinds": sorted(d), "text": txt})
            if kind == "media" and kind in d:
                for o in self.members(s.room):
                    if o.media_on and self.denied(o, "media"):
                        self.stop_denied_media(o, s.nick)
            return
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        if not o or not o.authed or o.room is None:
            return
        row = self.room_row(o.room)
        if not self.can_moderate(s, row) or (o.admin and not s.admin):
            s.send({"t": "err", "msg": "Cheklash uchun shu xonaning egasi, moderatori yoki admin bo'lish kerak."})
            return
        if kind in o.deny:
            o.deny.discard(kind)
            on = False
        else:
            o.deny.add(kind)
            on = True
        self.deny_mem[(o.room, self.person(o))] = set(o.deny)
        if kind == "media" and on and o.media_on:
            self.stop_denied_media(o, s.nick)
        self.to_room(o.room, {"t": "deny", "sid": o.sid, "nick": o.nick, "kind": kind, "on": on, "by": s.nick,
                              "deny": sorted(o.deny)})

    def stop_denied_media(self, o, by):
        """A broadcast cut by a ban is said both to the broadcaster and to the listeners."""
        o.media_on = False
        o.media_title = ""
        o.send({"t": "media_denied", "msg": "%s translyatsiyani taqiqladi, efiringiz to'xtatildi." % by})
        self.to_room(o.room, {"t": "media", "sid": o.sid, "nick": o.nick, "on": False, "title": "", "denied": True})

    async def c_room_ban(self, s, m):
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        if not o or not o.authed or o is s or o.room is None:
            return
        row = self.room_row(o.room)
        if not self.can_moderate(s, row) or (o.admin and not s.admin) or (self.can_manage(o, row) and not s.admin):
            s.send({"t": "err", "msg": "Bu odamni xonadan bloklashga huquqingiz yo'q."})
            return
        if o.room == MAIN_ROOM:
            s.send({"t": "err", "msg": "Asosiy xonadan bloklab bo'lmaydi. Serverdan bloklash: Ctrl+Alt+B."})
            return
        self.db.x("INSERT INTO room_bans(room,uid,ip,nick,by,ts) VALUES(?,?,?,?,?,?)",
                  (row["id"], o.uid, o.ip, o.nick, s.nick, time.time()))
        o.send({"t": "sys", "text": f"{s.nick} sizni {row['name']} xonasidan chiqarib, bloklab qo'ydi."})
        self.to_room(o.room, {"t": "sys", "text": f"{s.nick} {o.nick} ni xonadan chiqarib, blokladi."}, exclude=o)
        self.enter_room(o, self.outer_room(o, row), via_door=True)
        s.send({"t": "ok", "msg": f"{o.nick} xonadan bloklandi."})

    async def c_room_bans(self, s, m):
        rid = as_int(m.get("room"), 0, 10**9, s.room or 0)
        row = self.room_row(rid)
        if not self.can_moderate(s, row):
            s.send({"t": "err", "msg": "Xonaning bloklanganlar ro'yxatini faqat egasi, moderator va admin ko'radi."})
            return
        bans = [{"id": r["id"], "nick": r["nick"], "by": r["by"], "ts": r["ts"]}
                for r in self.db.q("SELECT * FROM room_bans WHERE room=? ORDER BY ts DESC", (rid,))]
        s.send({"t": "ban_list", "kind": "room", "room": rid, "room_name": row["name"], "bans": bans})

    async def c_room_unban(self, s, m):
        b = self.db.one("SELECT * FROM room_bans WHERE id=?", (as_int(m.get("id"), 0, 10**9, 0),))
        if not b:
            return
        if not self.can_moderate(s, self.room_row(b["room"])):
            s.send({"t": "err", "msg": "Huquqingiz yo'q."})
            return
        self.db.x("DELETE FROM room_bans WHERE id=?", (b["id"],))
        s.send({"t": "ok", "msg": f"{b['nick']} blokdan chiqarildi."})
        await self.c_room_bans(s, {"room": b["room"]})

    async def c_bans(self, s, m):
        if not self.can(s, "ban"):
            s.send({"t": "err", "msg": "Server bloklanganlari faqat bloklash huquqi borlarga ko'rinadi."})
            return
        now = time.time()
        bans = []
        for r in self.db.q("SELECT * FROM users WHERE banned=1"):
            if r["ban_until"] and r["ban_until"] < now:
                self.db.x("UPDATE users SET banned=0, ban_until=0 WHERE id=?", (r["id"],))
                continue
            bans.append({"id": "u%d" % r["id"], "nick": "%s (login %s)" % (r["nick"], r["login"]),
                         "kind": "akkaunt", "until": r["ban_until"] or FOREVER, "reason": r["ban_reason"] or "",
                         "by": r["ban_by"] or "", "ts": 0})
        for r in self.db.q("SELECT * FROM ipbans WHERE until>?", (now,)):
            bans.append({"id": "i" + r["ip"], "nick": "%sIP %s" % ((r["nick"] + ", ") if r["nick"] else "", r["ip"]),
                         "kind": "IP", "until": r["until"], "reason": r["reason"] or "", "by": r["by"] or "",
                         "ts": r["ts"] or 0})
        for (ip, login), (until, nick) in list(self.conn_wait.items()):
            if until > now:
                bans.append({"id": "f%s|%s" % (ip, login), "kind": "kutish (tez kirib-chiqdi)", "until": until,
                             "nick": "%s, IP %s" % (nick if login == "*mehmon" else "%s (login %s)" % (nick, login), ip),
                             "reason": "", "by": "", "ts": 0})
        s.send({"t": "ban_list", "kind": "server", "bans": bans, "fmt": 2})

    async def c_unban(self, s, m):
        if isinstance(m.get("ids"), list) and self.can(s, "ban"):
            for bid in m["ids"][:500]:
                if isinstance(bid, str):
                    self.unban_id(s, bid)
            await self.c_bans(s, {})
            return
        if not self.can(s, "ban"):
            return
        bid = clean_text(m.get("id"), 64)
        if bid.startswith("u"):
            self.db.x("UPDATE users SET banned=0 WHERE id=?", (as_int(bid[1:], 0, 10**9, 0),))
        elif bid.startswith("i"):
            self.db.x("DELETE FROM ipbans WHERE ip=?", (bid[1:],))
        s.send({"t": "ok", "msg": "Blokdan chiqarildi."})
        await self.c_bans(s, {})

    async def c_accounts(self, s, m):
        if not s.admin:
            s.send({"t": "err", "msg": "Akkauntlar ro'yxati faqat administratorga ko'rinadi."})
            return
        s.send({"t": "accounts", "users": [{"login": r["login"], "nick": r["nick"], "admin": bool(r["admin"]),
                                            "banned": bool(r["banned"])}
                                           for r in self.db.q("SELECT login,nick,admin,banned FROM users ORDER BY login")]})

    async def c_broadcast(self, s, m):
        if not self.can(s, "broadcast"):
            s.send({"t": "err", "msg": "Umumiy e'lonni faqat administrator yubora oladi."})
            return
        text = clean_text(m.get("text"), 500)
        if text:
            self.to_all({"t": "bcast", "sid": s.sid, "nick": s.nick, "text": text})

    async def c_move_user(self, s, m):
        o = self.sessions.get(as_int(m.get("sid"), 0, 10**9, 0))
        row = self.room_row(as_int(m.get("room"), 0, 10**9, 0))
        if not o or not o.authed or not row:
            return
        if not self.can(s, "move_users"):
            s.send({"t": "err", "msg": "Odamlarni ko'chirish huquqingiz yo'q."})
            return
        if o.room == row["id"]:
            s.send({"t": "err", "msg": f"{o.nick} allaqachon {row['name']} xonasida."})
            return
        if not self.can_manage(o, row):  # the room's own rules stand for a person moved into it
            if self.room_banned(o, row["id"]):
                s.send({"t": "err", "msg": f"{o.nick} {row['name']} xonasidan bloklangan, uni u yerga ko'chirib bo'lmaydi."})
                return
            if len(self.members(row["id"])) >= row["max_users"]:
                s.send({"t": "err", "msg": f"{row['name']} xonasi to'la, ko'chirib bo'lmaydi."})
                return
        if o is s:  # moving yourself: entering the room says enough
            self.enter_room(s, row["id"], via_door=True)
            return
        o.send({"t": "sys", "text": f"{s.nick} sizni {row['name']} xonasiga ko'chirdi."})
        self.enter_room(o, row["id"], via_door=True)
        s.send({"t": "ok", "msg": f"{o.nick} {row['name']} xonasiga ko'chirildi."})

    def stop_whisper(self, s):
        r = self.sessions.get(s.whisper_to) if s.whisper_to else None
        s.whisper_to = None
        if r and r.authed:
            r.send({"t": "whisper", "sid": s.sid, "nick": s.nick, "on": False})

    def lose_whisper(self, s, nick=""):
        """The listener is gone: the speaker's microphone may still be open, so silence it for a moment."""
        s.whisper_to = None
        s.hush = time.time() + 2.0
        s.hush_talk = True
        s.send({"t": "err", "msg": "%s serverdan chiqdi. Shivirlash to'xtatildi, mikrofon yopildi." % nick if nick else
                "Shivirlash to'xtatildi: bu odam serverda yo'q."})
        s.send({"t": "whisper_denied"})

    async def c_whisper(self, s, m):
        to = as_int(m.get("to"), 0, 10**9, 0)
        if not to:
            if s.whisper_to:
                self.stop_whisper(s)
                s.hush = time.time() + 0.3  # the last whispered packets may arrive after this message
            return
        r = self.sessions.get(to)
        if not r or not r.authed or r is s:
            self.stop_whisper(s)
            self.lose_whisper(s)
            return
        if r.roof:
            s.hush = time.time() + 2.0
            s.send({"t": "err", "msg": "%s tomda, tomdagilar hech kimni eshitmaydi." % r.nick})
            s.send({"t": "whisper_denied"})
            return
        if not self.can(s, "whisper"):
            s.hush = time.time() + 2.0
            s.send({"t": "err", "msg": "Sizga shivirlash huquqi berilmagan."})
            s.send({"t": "whisper_denied"})
            return
        if s.whisper_to and s.whisper_to != to:
            self.stop_whisper(s)
        s.whisper_to = to
        s.hush = 0.0
        s.hush_talk = False
        s.send({"t": "whisper_ok", "to": to})  # only now the speaker's program opens the microphone
        r.send({"t": "whisper", "sid": s.sid, "nick": s.nick, "on": True})

    async def c_recording(self, s, m):
        if m.get("on") and not self.can(s, "record"):
            s.send({"t": "err", "msg": "Sizga suhbatni yozib olish huquqi berilmagan."})
            s.send({"t": "rec_denied"})
            return
        s.recording = bool(m.get("on"))
        if s.room is not None:
            self.to_room(s.room, {"t": "recording", "sid": s.sid, "nick": s.nick, "on": s.recording})

    async def c_change_nick(self, s, m):
        nick = clean_text(m.get("nick"), 24)
        if len(nick) < 2 or s.guest:
            return
        if not self.can(s, "change_nick"):
            s.send({"t": "err", "msg": "Sizga nikni o'zgartirish huquqi berilmagan."})
            return
        if self.nick_taken(nick, s.uid):
            s.send({"t": "err", "msg": "Bu ism band. Boshqa ism yozing."})
            return
        s.nick = nick
        self.db.x("UPDATE users SET nick=? WHERE id=?", (nick, s.uid))
        self.to_room(s.room, {"t": "nick", "sid": s.sid, "nick": nick})
        s.send({"t": "nick_ok", "nick": nick})

    async def c_change_pw(self, s, m):
        if not s.uid:
            return
        old, new = m.get("old"), m.get("new")
        if not isinstance(old, str) or not isinstance(new, str) or len(new) < 8 or len(new) > 128:
            s.send({"t": "err", "msg": "Yangi parol kamida 8 belgi bo'lsin."})
            return
        row = self.db.one("SELECT pw FROM users WHERE id=?", (s.uid,))
        loop = asyncio.get_running_loop()
        if not await loop.run_in_executor(None, check_pw, old[:128], row["pw"]):
            s.send({"t": "pw_err"})
            s.send({"t": "err", "msg": "Eski parol noto'g'ri."})
            return
        h = await loop.run_in_executor(None, hash_pw, new)
        self.db.x("UPDATE users SET pw=? WHERE id=?", (h, s.uid))
        s.send({"t": "pw_ok"})
        s.send({"t": "ok", "msg": "Parol o'zgartirildi."})

    # ---------- files ----------
    async def c_files(self, s, m):
        rows = self.db.q("SELECT * FROM files WHERE room=? ORDER BY ts DESC", (s.room,))
        ttl = self.library.ttl()
        s.send({"t": "files", "room": s.room, "files": [
            {"id": r["id"], "name": r["name"], "size": r["size"], "uploader": r["uploader"], "ts": r["ts"],
             "mine": r["uploader_id"] == s.uid and s.uid is not None, "comp": bool(r["comp"]),
             "left": max(0, int(r["ts"] + ttl - time.time())) if r["comp"] and ttl else 0} for r in rows]})

    def free_space(self):
        """Space people may still use: the reserve and the uploads on their way are taken off."""
        busy = sum(p["size"] - p["got"] for p in self.parts.values())
        busy += sum(u["size"] - u["got"] for o in self.sessions.values() for u in o.uploads.values())
        return shutil.disk_usage(DATA).free - MIN_FREE - busy

    @staticmethod
    def fmt_size(n):
        n = max(0, n)
        return "%.1f GB" % (n / 1024 ** 3) if n >= 1024 ** 3 else "%d MB" % (n // 1024 ** 2)

    def upload_error(self, s, purpose, size):
        if s.guest or not s.uid:
            return "Fayl yuklash uchun ro'yxatdan o'ting."
        if purpose == "release":
            return None if self.free_space() > size else "Serverda joy yetmaydi."
        if purpose != "bg" and not self.can(s, "upload"):
            return "Sizga fayl yuklash huquqi berilmagan."
        if size <= 0:
            return "Bo'sh faylni yuklab bo'lmaydi."
        if purpose == "bg":
            if size > BG_MAX:
                return "Fon fayli %d MB dan oshmasin." % (BG_MAX // (1024 * 1024))
            n = self.db.one("SELECT COUNT(*) c FROM bgfiles b WHERE owner=? AND NOT EXISTS(SELECT 1 FROM rooms WHERE bg_file=b.id)",
                            (s.uid,))["c"]
            if n >= BG_UNUSED:
                return "Ishlatilmagan fon fayllaringiz ko'payib ketdi. Ertaga qayta urinib ko'ring."
        cap = as_int(s.limits.get("upload_mb"), 0, 10**7, 0) * 1024 * 1024
        if cap and purpose != "bg":
            used = self.db.one("SELECT COALESCE(SUM(size),0) z FROM files WHERE uploader_id=?", (s.uid,))["z"]
            if used + size > cap:
                return "Sizga ajratilgan joy yetmaydi: jami %s, band %s." % (self.fmt_size(cap), self.fmt_size(used))
        free = self.free_space()
        if size > free:
            return "Serverda joy yetarli emas. Fayl %s, bo'sh joy %s." % (self.fmt_size(size), self.fmt_size(free))
        return ""

    async def xfer(self, s, m):
        """A separate connection for one file, so voice and commands never wait behind it."""
        if sum(1 for o in self.sessions.values() if o.is_xfer and o.ip == s.ip) > MAX_XFER_PER_IP:
            s.send({"t": "x_err", "msg": "Bir vaqtda juda ko'p fayl yuklanyapti."})
        else:
            o = self.sessions.get(self.xtokens.get(str(m.get("token")), -1))
            if m.get("op") == "down":
                await self.xfer_down(s, o, m)
            elif m.get("op") == "up" and o:
                await self.xfer_up(s, o, m)
            else:
                s.send({"t": "x_err", "msg": "Avval serverga kiring."})
        try:
            await asyncio.wait_for(s.w.drain(), 60)
        except asyncio.TimeoutError:
            pass

    async def xfer_down(self, s, o, m):
        if m.get("kind") != "update" and not o:
            s.send({"t": "x_err", "msg": "Avval serverga kiring."})
            return
        if m.get("kind") not in ("update", "bg") and not self.can(o, "download"):
            s.send({"t": "x_err", "msg": "Sizga fayl yuklab olish huquqi berilmagan."})
            return
        name, path = self.find_file(o, m)
        if not path:
            s.send({"t": "x_err", "msg": name})
            return
        size = os.path.getsize(path)
        off = as_int(m.get("off"), 0, size, 0)
        s.send({"t": "x_begin", "size": size, "off": off, "name": name})
        with self.read_lock(path), open(path, "rb") as fh:
            fh.seek(off)
            while not s.closed:
                data = fh.read(XCHUNK)
                if not data:
                    break
                s.send_frame(3, data)
                await asyncio.wait_for(s.w.drain(), 120)
                s.last_rx = time.time()
        s.send({"t": "x_end", "size": size})

    async def xfer_up(self, s, o, m):
        pid = clean_text(m.get("id"), 40)
        p = self.parts.get(pid) if pid else None
        size = as_int(m.get("size"), 0, 10**15, 0)
        if p and (p["uid"] != o.uid or p["size"] != size):
            p = None
        if p and p["owner"] is not s and p["owner"] is not None:
            p["owner"].close()  # my broken connection, the server has not noticed yet
        if p is None:
            purpose = {"bg": "bg", "release": "release"}.get(m.get("purpose"), "file")
            if purpose == "release" and not (self.dev and self.dev.can(o, "release")):
                s.send({"t": "x_err", "msg": "Reliz yuklashga huquqingiz yo'q."})
                return
            room = o.room
            if purpose == "file" and m.get("room") is not None:
                room = as_int(m.get("room"), 0, 10**9, 0)
                if not self.was_in(o, room):
                    s.send({"t": "x_err", "msg": "Fayl tanlangan xonaga endi kira olmaysiz, yuklanmadi."})
                    return
            err = self.upload_error(o, purpose, size)
            if err:
                s.send({"t": "x_err", "msg": err})
                return
            pid = secrets.token_hex(12)
            p = self.parts[pid] = {
                "path": os.path.join(DATA, "tmp", pid), "size": size, "got": 0, "purpose": purpose, "room": room,
                "name": clean_text(m.get("name"), 120).replace("/", "_").replace("\\", "_") or "fayl",
                "uid": o.uid, "nick": o.nick, "ts": time.time(), "owner": None}
            open(p["path"], "wb").close()
        p["owner"] = s
        s.send({"t": "x_ok", "id": pid, "got": p["got"]})
        done = False
        try:
            with open(p["path"], "r+b") as fh:
                fh.seek(p["got"])
                while p["owner"] is s:
                    ln, typ = struct.unpack(">IB", await asyncio.wait_for(s.r.readexactly(5), 120))
                    if ln < 1 or ln > MAX_FRAME:
                        return
                    data = await asyncio.wait_for(s.r.readexactly(ln - 1), 120)
                    s.last_rx = p["ts"] = time.time()
                    s.bytes_in += ln + 4
                    if p["owner"] is not s:
                        return
                    if typ == 3:
                        if p["got"] + len(data) > p["size"]:
                            self.drop_part(pid)
                            s.send({"t": "x_err", "msg": "Fayl e'lon qilingan hajmdan katta."})
                            return
                        fh.write(data)
                        p["got"] += len(data)
                    elif typ == 1:
                        if json.loads(data.decode()).get("t") == "x_cancel":
                            fh.close()
                            self.drop_part(pid)
                            return
                        done = p["got"] == p["size"]
                        break
        except ValueError:
            return
        except OSError as e:
            if isinstance(e, (ConnectionError, ssl.SSLError, TimeoutError)):
                raise
            log.warning("file not written: %s", e)
            self.drop_part(pid)
            s.send({"t": "x_err", "msg": "Serverda faylni yozib bo'lmadi."})
            return
        finally:
            if p["owner"] is s:
                p["owner"] = None
        if not done:
            s.send({"t": "x_err", "msg": "Fayl to'liq kelmadi."})
            return
        self.parts.pop(pid, None)
        if self.finish_file(pid, p, p["uid"], p["nick"]):
            s.send({"t": "x_done", "id": pid, "name": p["name"]})
        else:
            s.send({"t": "x_err", "msg": "Xona o'chirilgan, fayl saqlanmadi."})

    def drop_part(self, pid):
        p = self.parts.pop(pid, None)
        if p:
            try:
                os.remove(p["path"])
            except OSError:
                pass

    def finish_file(self, uid, up, owner, nick):
        if up["purpose"] == "release":
            self.dev.release_uploaded(uid, up["path"], up["name"], up["size"], types_ns(nick))
            return True
        if up["purpose"] == "bg":
            shutil.move(up["path"], os.path.join(DATA, "bg", uid))
            self.db.x("INSERT INTO bgfiles(id,owner,size,name,ts) VALUES(?,?,?,?,?)", (uid, owner, up["size"], up["name"], time.time()))
            return True
        if not self.room_row(up["room"]):
            os.remove(up["path"])
            return False
        shutil.move(up["path"], os.path.join(DATA, "files", uid))
        self.db.x("INSERT INTO files(id,room,name,size,uploader,uploader_id,ts) VALUES(?,?,?,?,?,?,?)",
                  (uid, up["room"], up["name"], up["size"], nick, owner, time.time()))
        self.to_room(up["room"], {"t": "file_added", "nick": nick, "name": up["name"], "size": up["size"]})
        return True

    async def c_disk(self, s, m):
        """Who and which room takes how much space (administrators)."""
        if not s.admin:
            s.send({"t": "err", "msg": "Disk holati faqat administratorga ko'rinadi."})
            return
        rooms = [{"name": r["name"] or "o'chirilgan xona", "size": r["s"], "count": r["c"]} for r in self.db.q(
            "SELECT r.name, SUM(f.size) s, COUNT(*) c FROM files f LEFT JOIN rooms r ON r.id=f.room GROUP BY f.room ORDER BY s DESC")]
        people = [{"name": r["uploader"], "size": r["s"], "count": r["c"]} for r in self.db.q(
            "SELECT uploader, SUM(size) s, COUNT(*) c FROM files GROUP BY COALESCE(uploader_id, uploader) ORDER BY s DESC")]
        files = [{"id": r["id"], "name": r["name"], "size": r["size"], "uploader": r["uploader"], "ts": r["ts"], "room": r["rn"] or ""}
                 for r in self.db.q("SELECT f.*, r.name rn FROM files f LEFT JOIN rooms r ON r.id=f.room ORDER BY f.size DESC LIMIT 500")]
        s.send({"t": "disk", "free": max(0, self.free_space()), "rooms": rooms, "people": people, "files": files})

    async def c_up_begin(self, s, m):
        if s.guest or not s.uid:
            s.send({"t": "up_err", "req": m.get("req"), "msg": "Fayl yuklash uchun ro'yxatdan o'ting."})
            return
        if m.get("purpose") != "bg" and not self.can(s, "upload"):
            s.send({"t": "up_err", "req": m.get("req"), "msg": "Sizga fayl yuklash huquqi berilmagan."})
            return
        purpose = "bg" if m.get("purpose") == "bg" else "file"
        name = clean_text(m.get("name"), 120).replace("/", "_").replace("\\", "_") or "fayl"
        size = as_int(m.get("size"), 0, 10**12, 0)
        err = self.upload_error(s, purpose, size)
        if err:
            s.send({"t": "up_err", "req": m.get("req"), "msg": err})
            return
        if len(s.uploads) >= 50:
            s.send({"t": "up_err", "req": m.get("req"), "msg": "Bir vaqtda juda ko'p fayl yuklanyapti."})
            return
        uid = secrets.token_hex(12)
        path = os.path.join(DATA, "tmp", uid)
        s.uploads[uid] = {"fh": open(path, "wb"), "path": path, "size": size, "got": 0, "name": name,
                          "purpose": purpose, "room": s.room, "h": hashlib.sha256()}
        s.send({"t": "up_ok", "req": m.get("req"), "id": uid})

    async def c_up_chunk(self, s, m):
        up = s.uploads.get(m.get("id"))
        if not up:
            return
        try:
            data = base64.b64decode(m.get("data") or "", validate=True)
        except Exception:
            data = b""
        if up["got"] + len(data) > up["size"]:
            await self.abort_up(s, m.get("id"), "Fayl e'lon qilingan hajmdan katta.")
            return
        up["fh"].write(data)
        up["h"].update(data)
        up["got"] += len(data)
        if m.get("ack"):
            s.send({"t": "up_ack", "id": m.get("id"), "got": up["got"]})

    async def abort_up(self, s, uid, msg):
        up = s.uploads.pop(uid, None)
        if up:
            up["fh"].close()
            try:
                os.remove(up["path"])
            except OSError:
                pass
        s.send({"t": "up_err", "id": uid, "msg": msg})

    async def c_up_cancel(self, s, m):
        await self.abort_up(s, m.get("id"), "Bekor qilindi.")

    async def c_up_end(self, s, m):
        uid = m.get("id")
        up = s.uploads.get(uid)
        if not up:
            return
        if up["got"] != up["size"]:
            await self.abort_up(s, uid, "Fayl to'liq kelmadi.")
            return
        s.uploads.pop(uid)
        up["fh"].close()
        if self.finish_file(uid, up, s.uid, s.nick):
            s.send({"t": "up_done", "id": uid, "purpose": up["purpose"], "name": up["name"]})

    async def c_down(self, s, m):
        if not self.can(s, "download"):
            s.send({"t": "down_err", "req": m.get("req"), "msg": "Sizga fayl yuklab olish huquqi berilmagan."})
            return
        if getattr(s, "downs", 0) >= 3:
            s.send({"t": "down_err", "req": m.get("req"), "msg": "Bir vaqtda ko'pi bilan 3 ta yuklab olish."})
            return
        s.downs = getattr(s, "downs", 0) + 1

        async def run():
            try:
                await self._down(s, m)
            except (ConnectionError, ssl.SSLError):
                pass
            finally:
                s.downs -= 1
        asyncio.create_task(run())

    def find_file(self, s, m):
        """(name, path) of a file a person may download, or (error text, None)."""
        fid = clean_text(m.get("id"), 40)
        if m.get("kind") == "release" and self.dev and s and self.dev.can(s, "release"):
            path = os.path.join(DATA, "update", "pending", fid)
            if not re.match(r"^[0-9a-f]{24}$", fid) or not os.path.exists(path):
                return "Fayl topilmadi.", None
            return "release.exe", path
        if m.get("kind") == "update":
            try:
                with open(os.path.join(DATA, "update", "update_test.json" if fid == "test" else "update.json"),
                          encoding="utf-8") as fh:
                    fname = os.path.basename(json.load(fh)["file"])
            except Exception:
                fname = ""
            path = os.path.join(DATA, "update", fname)
            if not fname or not os.path.exists(path):
                return "Yangilanish fayli topilmadi.", None
            row = {"name": fname}
            fid = "0" * 24
        elif m.get("kind") == "bg":
            row = self.db.one("SELECT * FROM bgfiles WHERE id=?", (fid,))
            path = os.path.join(DATA, "bg", fid)
        else:
            row = self.db.one("SELECT * FROM files WHERE id=?", (fid,))
            if row and not s.admin and not self.was_in(s, row["room"]):
                row = None
            path = os.path.join(DATA, "files", fid)
        if not row or not re.match(r"^[0-9a-f]{24}$", fid) or not os.path.exists(path):
            return "Fayl topilmadi.", None
        return row["name"], path

    async def _down(self, s, m):
        req = m.get("req")
        name, path = self.find_file(s, m)
        if not path:
            s.send({"t": "down_err", "req": req, "msg": name})
            return
        size = os.path.getsize(path)
        s.send({"t": "down_begin", "req": req, "size": size, "name": name})
        sent = 0
        with self.read_lock(path), open(path, "rb") as fh:
            while not s.closed:
                data = fh.read(CHUNK)
                if not data:
                    break
                sent += len(data)
                s.send({"t": "down_chunk", "req": req, "data": base64.b64encode(data).decode()})
                await s.w.drain()
        s.send({"t": "down_end", "req": req, "size": sent})

    async def c_file_del(self, s, m):
        fid = clean_text(m.get("id"), 40)
        row = self.db.one("SELECT * FROM files WHERE id=?", (fid,))
        if not row:
            return
        room = self.room_row(row["room"])
        if not (s.admin or (s.uid and row["uploader_id"] == s.uid) or (room and self.can_manage(s, room))):
            s.send({"t": "err", "msg": "Bu faylni o'chirishga huquqingiz yo'q."})
            return
        try:
            os.remove(os.path.join(DATA, "files", fid))
        except OSError:
            pass
        self.db.x("DELETE FROM files WHERE id=?", (fid,))
        s.send({"t": "ok", "msg": f"{row['name']} o'chirildi."})
        self.to_room(row["room"], {"t": "file_removed", "name": row["name"]})

    # ---------- run ----------
    async def reaper(self):
        while True:
            await asyncio.sleep(15)
            try:
                await self.reap_once()
            except Exception:
                log.exception("reaper failed")  # one bad step must not stop the watching for good

    async def reap_once(self):
        now = time.time()
        limit = max(75, as_int(self.settings.get("user_timeout"), 20, 3600, 60) + 15)
        for s in list(self.sessions.values()):
            try:
                if now - s.last_rx > (150 if s.is_xfer else limit):
                    await self.drop(s)
                else:
                    self.save_place(s)
            except Exception:
                log.exception("session check failed")  # the others are still checked
        for key in list(self.seen):
            rooms = {r: v for r, v in self.seen[key].items() if now - v[0] < SEEN_KEEP}
            if rooms:
                self.seen[key] = rooms
            else:
                del self.seen[key]
        for pid in [k for k, p in self.parts.items() if p["owner"] is None and now - p["ts"] > PART_KEEP]:
            self.drop_part(pid)
        try:
            self.library.expire()
        except Exception:
            log.exception("expiring saved files failed")
        free = shutil.disk_usage(DATA).free
        if free < WARN_FREE and now - self.disk_warned > 6 * 3600:
            self.disk_warned = now
            for s in self.sessions.values():
                if s.authed and s.admin:
                    s.send({"t": "sys", "text": "Diqqat, serverda bo'sh joy kamaydi: fayllar uchun %s qoldi. Katta fayllarni "
                            "o'chirish: Server menyusida Fayllar egallagan joy." % self.fmt_size(self.free_space())})
        for f in os.listdir(os.path.join(DATA, "bg")):
            if not self.db.one("SELECT 1 FROM rooms WHERE bg_file=?", (f,)):
                p = os.path.join(DATA, "bg", f)
                if now - os.path.getmtime(p) > 86400:
                    os.remove(p)
                    self.db.x("DELETE FROM bgfiles WHERE id=?", (f,))

    def write_status(self, running=True):
        """For 'shamstalk-server status': read by the command, never by people."""
        st = {"running": running, "version": VERSION, "pid": os.getpid(), "ts": time.time(), "started": self.started,
              "online": sum(1 for o in self.sessions.values() if o.authed), "peak": self.peak, "served": self.served,
              "port": PORT, "udp_port": UDP_PORT, "listed": bool(self.settings.get("listed")), "listed_state": self.listed_state,
              "name": self.settings.get("server_name", ""), "rooms": self.db.one("SELECT COUNT(*) n FROM rooms")["n"],
              "accounts": self.db.one("SELECT COUNT(*) n FROM users")["n"],
              "new_version": self.server_new["version"] if self.server_new else ""}
        try:
            with open(os.path.join(DATA, "status.json.tmp"), "w", encoding="utf-8") as fh:
                json.dump(st, fh)
            os.replace(os.path.join(DATA, "status.json.tmp"), os.path.join(DATA, "status.json"))
        except OSError:
            pass

    async def status_loop(self):
        n = 0
        while True:
            if n % 15 == 0:
                self.write_status()
                if self.dev:
                    try:
                        self.dev.tick()
                    except Exception:
                        log.exception("developer panel tick failed")
            n += 1
            if os.path.exists(os.path.join(DATA, "stop.request")):  # the Windows window (no signals there)
                try:
                    os.remove(os.path.join(DATA, "stop.request"))
                except OSError:
                    pass
                log.info("stop requested")
                self.stop_ev.set()
                return
            await asyncio.sleep(1)

    async def main(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        make_cert(DATA)
        ctx.load_cert_chain(os.path.join(DATA, "cert.pem"), os.path.join(DATA, "key.pem"))
        loop = asyncio.get_running_loop()
        try:
            tr, self.udp = await loop.create_datagram_endpoint(lambda: UDP(self), local_addr=(HOST, UDP_PORT))
            srv = await asyncio.start_server(self.handle, HOST, PORT, ssl=ctx, limit=MAX_FRAME * 2,
                                             ssl_handshake_timeout=15)
        except OSError as e:
            log.error("port %d cannot be used (is the server already running, or another program on it?): %s", PORT, e)
            os._exit(1)
        log.info("Shams Talk %s listening on %s:%s%s", VERSION, HOST, PORT, "" if UDP_PORT == PORT else " (UDP %d)" % UDP_PORT)
        code = self.admin_code()
        if code:
            log.info("admin code file present")
        asyncio.create_task(self.reaper())
        asyncio.create_task(self.update_watch())
        asyncio.create_task(self.server_update_loop())
        self.stop_ev = asyncio.Event()
        asyncio.create_task(self.status_loop())
        if not DIRECTORY:
            asyncio.create_task(dir_mod.announce_loop(self, CONF))
        stop = self.stop_ev
        try:
            loop.add_signal_handler(signal.SIGTERM, stop.set)
        except NotImplementedError:
            pass
        async with srv:
            await stop.wait()
            for s in self.sessions.values():
                self.save_place(s)
            sin = self.gone_in + sum(o.bytes_in for o in self.sessions.values())
            sout = self.gone_out + sum(o.bytes_out for o in self.sessions.values())
            log.info("stopped; places saved; since start: in %d MB, out %d MB, %d logins",
                     sin // 2 ** 20, sout // 2 ** 20, self.served)
            self.write_status(False)
            os._exit(0)  # decoder threads must not hold the restart


def types_ns(nick):
    import types
    return types.SimpleNamespace(nick=nick)


def make_cert(data):
    """A new server makes its own certificate once; it never changes afterwards (people's programs remember it)."""
    cert, key = os.path.join(data, "cert.pem"), os.path.join(data, "key.pem")
    if os.path.exists(cert) and os.path.exists(key):
        return False
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Shams Talk server")])
    now = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=365 * 50)).sign(k, hashes.SHA256()))
    os.makedirs(data, exist_ok=True)
    with open(key, "wb") as fh:
        fh.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    try:
        os.chmod(key, 0o600)
    except OSError:
        pass
    with open(cert, "wb") as fh:
        fh.write(c.public_bytes(serialization.Encoding.PEM))
    log.info("a new certificate was made")
    return True


def fingerprint(data):
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    c = x509.load_pem_x509_certificate(open(os.path.join(data, "cert.pem"), "rb").read())
    return hashlib.sha256(c.public_bytes(serialization.Encoding.DER)).hexdigest()


def setup_logging():
    """Always English, also into data/logs with a limited size."""
    from logging.handlers import RotatingFileHandler
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    h = logging.StreamHandler()
    h.setFormatter(fmt)
    root.addHandler(h)
    try:
        os.makedirs(os.path.join(DATA, "logs"), exist_ok=True)
        f = RotatingFileHandler(os.path.join(DATA, "logs", "server.log"), maxBytes=CONF.int("log_size_mb") * 2 ** 20,
                                backupCount=2, encoding="utf-8")
        f.setFormatter(fmt)
        root.addHandler(f)
    except OSError:
        pass


def run():
    setup_logging()
    asyncio.run(Server().main())


if __name__ == "__main__":
    run()
