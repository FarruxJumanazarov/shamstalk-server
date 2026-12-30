"""The list of open servers. The official server keeps it (Directory); every other server that wants to be
in it tells the official one about itself every five minutes (announce_loop)."""
import asyncio
import base64
import hashlib
import json
import logging
import os
import ssl
import struct
import time

log = logging.getLogger("shams")
ALIVE = 15 * 60  # a server that did not speak for this long leaves the list
ANNOUNCE_EVERY = 5 * 60
REASONS = {"fake", "bad", "spam", "other"}
REASON_TEXT = {"fake": "soxta nom yoki aldash", "bad": "yomon mazmun", "spam": "spam", "other": "boshqa"}


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


async def probe(host, port, timeout=8):
    """Connects like a program would: (certificate fingerprint, greeting) or raises."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    r, w = await asyncio.wait_for(asyncio.open_connection(host, port, ssl=ctx), timeout)
    try:
        der = w.get_extra_info("ssl_object").getpeercert(binary_form=True)
        hdr = await asyncio.wait_for(r.readexactly(5), timeout)
        ln, typ = struct.unpack(">IB", hdr)
        if typ != 1 or not 1 < ln < 4096:
            raise ConnectionError("not a Shams Talk server")
        hello = json.loads((await asyncio.wait_for(r.readexactly(ln - 1), timeout)).decode())
        if hello.get("t") != "hello" or hello.get("server") != "Shams Talk":
            raise ConnectionError("not a Shams Talk server")
        return hashlib.sha256(der).hexdigest(), hello
    finally:
        w.close()


def clean(s, n):
    if not isinstance(s, str):
        return ""
    return "".join(ch for ch in s if ord(ch) >= 32 and ch != "\x7f").strip()[:n]


class Directory:
    def __init__(self, srv, data_dir):
        self.srv = srv
        self.db = srv.db
        self.key_path = os.path.join(data_dir, "verify_key.pem")
        self.last_ann = {}
        self.db.x("""CREATE TABLE IF NOT EXISTS dir_servers(key TEXT PRIMARY KEY, host TEXT, port INTEGER, pin TEXT,
            name TEXT, motd TEXT, online INTEGER, version TEXT, last REAL, first REAL, hidden INTEGER DEFAULT 0,
            blocked INTEGER DEFAULT 0)""")
        self.db.x("""CREATE TABLE IF NOT EXISTS dir_reports(id INTEGER PRIMARY KEY, key TEXT, host TEXT, port INTEGER,
            name TEXT, reason TEXT, note TEXT, login TEXT, at REAL, closed INTEGER DEFAULT 0)""")
        self.db.x("""CREATE TABLE IF NOT EXISTS dir_verified(pin TEXT PRIMARY KEY, key TEXT, name TEXT, host TEXT,
            port INTEGER, since REAL)""")

    # ---------- signed list of verified servers ----------
    def signer(self):
        if not os.path.exists(self.key_path):
            return None
        from cryptography.hazmat.primitives import serialization
        try:
            return serialization.load_pem_private_key(open(self.key_path, "rb").read(), None)
        except Exception:
            log.warning("verify_key.pem could not be read: no verified servers are shown")
            return None

    def verified_blob(self):
        key = self.signer()
        if key is None:
            return None
        servers = [{"pin": r["pin"], "name": r["name"], "host": r["host"], "port": r["port"], "since": r["since"]}
                   for r in self.db.q("SELECT * FROM dir_verified ORDER BY since")]
        data = canon({"ts": time.time(), "servers": servers}).decode()
        return {"data": data, "sig": base64.b64encode(key.sign(data.encode())).decode()}

    # ---------- messages before logging in ----------
    async def handle(self, s, m):
        t = m.get("t")
        if t == "dir_list":
            s.send(self.list_msg())
        elif t == "dir_announce":
            s.send(await self.announce(s, m))
        elif t == "dir_probe":
            s.send(await self.port_probe(s, m))
        elif t == "dir_report":
            s.send(await self.report(s, m))

    def list_msg(self):
        now = time.time()
        rows = self.db.q("SELECT * FROM dir_servers WHERE last>? AND hidden=0 AND blocked=0", (now - ALIVE,))
        ver = {r["pin"] for r in self.db.q("SELECT pin FROM dir_verified")}
        out = [{"host": r["host"], "port": r["port"], "pin": r["pin"], "name": r["name"], "motd": r["motd"],
                "online": r["online"], "version": r["version"], "verified": r["pin"] in ver} for r in rows]
        out.sort(key=lambda e: (not e["verified"], -e["online"], e["name"].lower()))
        return {"t": "dir_list", "servers": out, "verified": self.verified_blob()}

    async def announce(self, s, m):
        now = time.time()
        if now - self.last_ann.get(s.ip, 0) < 60:
            return {"t": "dir_announce", "ok": False, "msg": "too often"}
        self.last_ann[s.ip] = now
        port = m.get("port")
        if not isinstance(port, int) or not 1 <= port <= 65535:
            return {"t": "dir_announce", "ok": False, "msg": "bad port"}
        host = clean(m.get("public_host"), 120).lower() or s.ip
        key = "%s:%d" % (host, port)
        row = self.db.one("SELECT * FROM dir_servers WHERE key=?", (key,))
        if row and row["blocked"]:
            return {"t": "dir_announce", "ok": False, "msg": "blocked"}
        try:
            fp, hello = await probe(host, port)
        except Exception as e:
            return {"t": "dir_announce", "ok": False, "msg": "not reachable from the internet: %s" % type(e).__name__}
        vals = (host, port, fp, clean(m.get("name"), 60) or host, clean(m.get("motd"), 300),
                max(0, min(100000, int(m.get("online") or 0))), clean(str(hello.get("version", "")), 20), now)
        if row:
            if row["pin"] and row["pin"] != fp:
                self.db.x("DELETE FROM dir_verified WHERE pin=?", (row["pin"],))  # another server now: not verified
                log.info("open server %s changed its certificate", key)
            self.db.x("UPDATE dir_servers SET host=?,port=?,pin=?,name=?,motd=?,online=?,version=?,last=? WHERE key=?",
                      vals + (key,))
        else:
            self.db.x("INSERT INTO dir_servers(host,port,pin,name,motd,online,version,last,first,key) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?)", vals + (now, key))
            log.info("new open server: %s", key)
        hidden = bool(row and row["hidden"])
        notices = self.srv.dev.owner_notices(key) if self.srv.dev else []
        return {"t": "dir_announce", "ok": True, "listed": not hidden, "key": key, "notices": notices}

    async def port_probe(self, s, m):
        """The setup of a server asks: can the internet reach my port? Answered from here, from outside."""
        port = m.get("port")
        if not isinstance(port, int) or not 1 <= port <= 65535:
            return {"t": "dir_probe", "ok": False}
        if time.time() - self.last_ann.get(("probe", s.ip), 0) < 10:
            return {"t": "dir_probe", "ok": False, "msg": "too often"}
        self.last_ann[("probe", s.ip)] = time.time()
        try:
            fp, _ = await probe(s.ip, port)
            return {"t": "dir_probe", "ok": True, "ip": s.ip, "pin": fp}
        except Exception:
            return {"t": "dir_probe", "ok": False, "ip": s.ip}

    async def report(self, s, m):
        login = clean(m.get("login"), 20).lower()
        pw = m.get("password") if isinstance(m.get("password"), str) else ""
        rep = m.get("report") if isinstance(m.get("report"), dict) else {}
        u = self.db.one("SELECT * FROM users WHERE login=?", (login,)) if login else None
        loop = asyncio.get_running_loop()
        from shams_server import check_pw
        if not u or not pw or not await loop.run_in_executor(None, check_pw, pw, u["pw"]):
            self.srv.login_failed(s.ip, login)
            return {"t": "dir_report", "ok": False, "msg": "Login yoki parol noto'g'ri."}
        if u["banned"] and not (u["ban_until"] and u["ban_until"] < time.time()):
            return {"t": "dir_report", "ok": False, "msg": "Login yoki parol noto'g'ri."}
        key = clean(rep.get("key"), 140).lower()
        reason = rep.get("reason") if rep.get("reason") in REASONS else "other"
        if not key or not self.db.one("SELECT 1 FROM dir_servers WHERE key=?", (key,)):
            return {"t": "dir_report", "ok": False, "msg": "Bu server ochiq ro'yxatda yo'q."}
        if self.db.one("SELECT 1 FROM dir_reports WHERE login=? AND key=? AND at>?", (login, key, time.time() - 86400)):
            return {"t": "dir_report", "ok": False, "msg": "Bu serverga bugun shikoyat qilgansiz. Ertaga qayta yozishingiz mumkin."}
        row = self.db.one("SELECT * FROM dir_servers WHERE key=?", (key,))
        self.db.x("INSERT INTO dir_reports(key,host,port,name,reason,note,login,at) VALUES(?,?,?,?,?,?,?,?)",
                  (key, row["host"], row["port"], row["name"], reason, clean(rep.get("note"), 500), login, time.time()))
        log.info("complaint about open server %s", key)
        for o in list(self.srv.sessions.values()):
            if o.authed and o.root:
                o.send({"t": "sys", "text": "Yangi shikoyat: %s serveri, sabab: %s. Ko'rish: admin paneli, Ochiq serverlar"
                        % (row["name"], REASON_TEXT[reason])})
        return {"t": "dir_report", "ok": True, "msg": "Shikoyat yuborildi. Rahmat"}

    # ---------- the main administrator ----------
    def admin_msg(self):
        now = time.time()
        ver = {r["pin"]: r["since"] for r in self.db.q("SELECT pin, since FROM dir_verified")}
        servers = [{"key": r["key"], "host": r["host"], "port": r["port"], "name": r["name"], "online": r["online"],
                    "version": r["version"],
                    "alive": r["last"] > now - ALIVE, "hidden": bool(r["hidden"]), "blocked": bool(r["blocked"]),
                    "verified": ver.get(r["pin"], 0), "first": r["first"], "last": r["last"],
                    "reports": self.db.one("SELECT COUNT(*) n FROM dir_reports WHERE key=? AND closed=0", (r["key"],))["n"]}
                   for r in self.db.q("SELECT * FROM dir_servers ORDER BY last DESC LIMIT 500")]
        reports = [dict(r) for r in self.db.q("SELECT * FROM dir_reports WHERE closed=0 ORDER BY at DESC LIMIT 300")]
        return {"t": "dir_admin", "servers": servers, "reports": reports, "can_verify": self.signer() is not None}

    def admin_act(self, s, m):
        """hide, show, block, unblock, verify, unverify, close (a complaint). Answers with the new list."""
        act, key = m.get("act"), clean(m.get("key"), 140).lower()
        row = self.db.one("SELECT * FROM dir_servers WHERE key=?", (key,)) if key else None
        if act == "close":
            self.db.x("UPDATE dir_reports SET closed=1 WHERE id=?", (int(m.get("id") or 0),))
        elif not row:
            return {"t": "err", "msg": "Bunday server ro'yxatda yo'q."}
        elif act in ("hide", "show"):
            self.db.x("UPDATE dir_servers SET hidden=? WHERE key=?", (int(act == "hide"), key))
        elif act in ("block", "unblock"):
            self.db.x("UPDATE dir_servers SET blocked=?, hidden=? WHERE key=?", (int(act == "block"), int(act == "block"), key))
            if act == "block":
                self.db.x("DELETE FROM dir_verified WHERE key=?", (key,))
        elif act == "verify":
            if self.signer() is None:
                return {"t": "err", "msg": "Tasdiqlash kaliti (verify_key.pem) serverda yo'q."}
            self.db.x("INSERT OR REPLACE INTO dir_verified(pin,key,name,host,port,since) VALUES(?,?,?,?,?,?)",
                      (row["pin"], key, row["name"], row["host"], row["port"], time.time()))
        elif act == "unverify":
            self.db.x("DELETE FROM dir_verified WHERE key=? OR pin=?", (key, row["pin"]))
        else:
            return {"t": "err", "msg": "?"}
        if act in ("block", "hide"):
            self.db.x("UPDATE dir_reports SET closed=1 WHERE key=?", (key,))  # dealt with
        self.srv.alog(s, "open_server_" + act, key)
        log.info("open server %s: %s by %s", key or m.get("id"), act, s.login)
        return self.admin_msg()


async def announce_loop(srv, conf):
    """A server listed by its owner tells the official one about itself; a stopped server just goes quiet."""
    told = None
    while True:
        if srv.settings.get("listed"):
            msg = {"t": "dir_announce", "port": conf.port, "public_host": conf.get("public_host"),
                   "name": srv.settings.get("server_name", ""), "motd": srv.settings.get("motd", "")[:300],
                   "online": sum(1 for o in srv.sessions.values() if o.authed)}
            try:
                ans = await ask_official(conf, msg, "dir_announce")
                state = "ok" if ans.get("ok") and ans.get("listed") else ans.get("msg") or "hidden"
                srv.take_notices(ans.get("notices"))
            except Exception as e:
                state = "official server not reachable: %s" % type(e).__name__
            if state != told:
                log.info("open servers list: %s", "listed" if state == "ok" else state)
                told = state
            srv.listed_state = state
        await asyncio.sleep(ANNOUNCE_EVERY)


async def ask_official(conf, msg, want, timeout=20):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    r, w = await asyncio.wait_for(asyncio.open_connection(conf.get("official_host"), conf.int("official_port"), ssl=ctx), timeout)
    try:
        der = w.get_extra_info("ssl_object").getpeercert(binary_form=True)
        if hashlib.sha256(der).hexdigest() != OFFICIAL_PIN and not os.environ.get("SHAMS_DEV_OFFICIAL"):
            raise ConnectionError("the official server's certificate is wrong")
        b = json.dumps(msg).encode()
        w.write(struct.pack(">IB", len(b) + 1, 1) + b)
        await w.drain()
        while True:
            ln, typ = struct.unpack(">IB", await asyncio.wait_for(r.readexactly(5), timeout))
            data = await asyncio.wait_for(r.readexactly(ln - 1), timeout)
            if typ == 1:
                m = json.loads(data.decode())
                if m.get("t") in (want, "err"):
                    return m
    finally:
        w.close()


OFFICIAL_PIN = "635cb846b9142c2786777dc937c0368c91028f7d432da275ea1c4a32add6f053"
