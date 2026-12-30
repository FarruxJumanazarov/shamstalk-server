"""The developer panel of the official server: system administrators and their rights, suggestions and bug
reports with replies, announcements (to everybody and to the owners of open servers), daily statistics, releases
(signed on the developer's own computer; testers first if wanted), the server's own controls and the signed list of
the team shown in every program. Only the official server (directory = yes) runs this."""
import base64
import json
import logging
import os
import secrets
import shutil
import time

log = logging.getLogger("shams")

RIGHTS = ["view", "dir_hide", "dir_verify", "reports", "feedback", "announce", "stats", "server", "release",
          "testers", "sysadmins"]
ROLE_OF = [("release", "relizlar va sinov"), ("feedback", "takliflar bilan ishlash"),
           ("dir_hide", "ochiq serverlar va shikoyatlar"), ("announce", "e'lonlar"), ("server", "server boshqaruvi")]
FB_KINDS = {"idea": "taklif", "bug": "xato", "other": "boshqa"}
FB_STATUS = ["yangi", "ko'rib chiqilyapti", "qilindi", "rad etildi", "yopildi"]
FB_PER_DAY = 5
STATS_DAYS = 365


def now_day(t=None):
    return time.strftime("%Y-%m-%d", time.localtime(t or time.time()))


def clean(s, n):
    if not isinstance(s, str):
        return ""
    return "".join(ch for ch in s if ch in "\n\t" or (ord(ch) >= 32 and ch != "\x7f")).strip()[:n]


class Dev:
    def __init__(self, srv, data_dir):
        self.srv = srv
        self.db = srv.db
        self.data = data_dir
        self.upd = os.path.join(data_dir, "update")
        os.makedirs(os.path.join(self.upd, "pending"), exist_ok=True)
        x = self.db.x
        x("""CREATE TABLE IF NOT EXISTS sys_admins(uid INTEGER PRIMARY KEY, rights TEXT, since REAL, by TEXT,
            display TEXT DEFAULT '', about TEXT DEFAULT '')""")
        x("""CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, kind TEXT, text TEXT, uid INTEGER, login TEXT,
            nick TEXT, ticket TEXT, version TEXT, lang TEXT, os TEXT, server TEXT, ip TEXT, ts REAL,
            status TEXT DEFAULT 'yangi', log TEXT DEFAULT '', dup_of INTEGER DEFAULT 0, votes INTEGER DEFAULT 1,
            test TEXT DEFAULT '')""")
        x("""CREATE TABLE IF NOT EXISTS feedback_msgs(id INTEGER PRIMARY KEY, fid INTEGER, dev INTEGER, author TEXT,
            text TEXT, ts REAL, seen INTEGER DEFAULT 0)""")
        x("""CREATE TABLE IF NOT EXISTS announcements(id INTEGER PRIMARY KEY, target TEXT, uz TEXT, ru TEXT, en TEXT,
            ts REAL, by TEXT, server TEXT DEFAULT '', delivered INTEGER DEFAULT 0)""")
        x("CREATE TABLE IF NOT EXISTS ann_seen(aid INTEGER, who TEXT, PRIMARY KEY(aid, who))")
        x("""CREATE TABLE IF NOT EXISTS stats_daily(day TEXT PRIMARY KEY, peak INTEGER, logins INTEGER, accounts INTEGER,
            versions TEXT, servers INTEGER, traffic INTEGER)""")
        x("""CREATE TABLE IF NOT EXISTS testers(uid INTEGER PRIMARY KEY, state TEXT, ts REAL)""")
        x("""CREATE TABLE IF NOT EXISTS releases(id TEXT PRIMARY KEY, version TEXT, size INTEGER, name TEXT, notes TEXT,
            notes_ru TEXT, auto INTEGER, channel TEXT, by TEXT, ts REAL, state TEXT)""")
        self.day = now_day()
        r = self.db.one("SELECT * FROM stats_daily WHERE day=?", (self.day,))
        self.today = dict(r) if r else {"peak": 0, "logins": 0, "accounts": 0, "traffic": 0}
        self.versions_seen = {}
        self.restart_at = 0

    # ---------- who may do what ----------
    def rights_of(self, s):
        if not s.uid:
            return set()
        if s.root:
            return set(RIGHTS) | {"root"}
        r = self.db.one("SELECT rights FROM sys_admins WHERE uid=?", (s.uid,))
        if not r:
            return set()
        try:
            return {x for x in json.loads(r["rights"] or "[]") if x in RIGHTS} | {"view"}
        except ValueError:
            return {"view"}

    def can(self, s, right):
        return right in self.rights_of(s)

    # ---------- statistics (numbers only, never who did what) ----------
    def on_login(self, s):
        self.roll()
        self.today["logins"] = self.today.get("logins", 0) + 1
        online = sum(1 for o in self.srv.sessions.values() if o.authed)
        self.today["peak"] = max(self.today.get("peak", 0), online)
        if s.client_version:
            self.versions_seen[s.client_version] = self.versions_seen.get(s.client_version, 0) + 1

    def on_register(self):
        self.roll()
        self.today["accounts"] = self.today.get("accounts", 0) + 1

    def roll(self):
        d = now_day()
        if d != self.day:
            self.save_stats()
            self.day, self.today, self.versions_seen = d, {"peak": 0, "logins": 0, "accounts": 0, "traffic": 0}, {}

    def save_stats(self):
        srv = self.srv
        servers = self.db.one("SELECT COUNT(*) n FROM dir_servers WHERE last>?", (time.time() - 900,))["n"] \
            if srv.directory else 0
        traffic = srv.gone_out + sum(o.bytes_out for o in srv.sessions.values())
        self.db.x("INSERT OR REPLACE INTO stats_daily(day,peak,logins,accounts,versions,servers,traffic) VALUES(?,?,?,?,?,?,?)",
                  (self.day, self.today.get("peak", 0), self.today.get("logins", 0), self.today.get("accounts", 0),
                   json.dumps(self.versions_seen), servers, traffic // 2 ** 20))
        old = time.strftime("%Y-%m-%d", time.localtime(time.time() - STATS_DAYS * 86400))
        self.db.x("DELETE FROM stats_daily WHERE day<?", (old,))

    def tick(self):
        """Every 15 seconds from the status loop."""
        self.roll()
        self.save_stats()
        if self.restart_at and time.time() >= self.restart_at:
            self.restart_at = 0
            log.info("restart asked from the developer panel")
            self.srv.stop_ev.set()  # systemd starts it again

    # ---------- the overview ----------
    def overview(self):
        srv = self.srv
        authed = [o for o in srv.sessions.values() if o.authed]
        vers = {}
        for o in authed:
            vers[o.client_version or "?"] = vers.get(o.client_version or "?", 0) + 1
        out = {"version": srv_version(), "up": int(time.time() - srv.started), "online": len(authed),
               "peak_today": self.today.get("peak", 0), "free": shutil.disk_usage(self.data).free,
               "traffic_mb": (srv.gone_out + sum(o.bytes_out for o in srv.sessions.values())) // 2 ** 20,
               "versions": sorted(vers.items(), key=lambda kv: -kv[1])}
        if srv.directory:
            rows = self.db.q("SELECT version, online FROM dir_servers WHERE last>? AND blocked=0", (time.time() - 900,))
            sv = {}
            for r in rows:
                sv[r["version"] or "?"] = sv.get(r["version"] or "?", 0) + 1
            out.update(servers=len(rows), servers_online=sum(r["online"] for r in rows), server_versions=sorted(sv.items()),
                       verified=self.db.one("SELECT COUNT(*) n FROM dir_verified")["n"],
                       reports=self.db.one("SELECT COUNT(*) n FROM dir_reports WHERE closed=0")["n"])
        out["feedback_new"] = self.db.one("SELECT COUNT(*) n FROM feedback WHERE status='yangi' AND dup_of=0")["n"]
        out["release"] = self.release_state()
        return out

    # ---------- system administrators ----------
    def admins(self):
        out = []
        for r in self.db.q("SELECT a.*, u.login, u.nick, u.admin FROM sys_admins a JOIN users u ON u.id=a.uid ORDER BY a.since"):
            d = dict(r)
            d["rights"] = json.loads(r["rights"] or "[]")
            d["role"] = role_text(d["rights"])
            out.append(d)
        return out

    def admin_set(self, s, m):
        """Add or change a system administrator; the official server's own admin flag is a separate choice."""
        if not self.can(s, "sysadmins"):
            return "Tizim adminlarini faqat bosh ishlab chiquvchi yoki shu huquqi borlar tayinlaydi."
        login = clean(m.get("login"), 20).lower()
        u = self.db.one("SELECT * FROM users WHERE login=?", (login,))
        if not u:
            return "Rasmiy serverda bunday hisob yo'q."
        if u["root"]:
            return "Bu bosh ishlab chiquvchi: uning huquqlari o'zgarmaydi."
        mine = self.rights_of(s)
        want = {x for x in (m.get("rights") or []) if x in RIGHTS}
        if not s.root and not want <= mine:  # nobody gives more than they have
            return "O'zingizda yo'q huquqni bera olmaysiz."
        new = not self.db.one("SELECT 1 FROM sys_admins WHERE uid=?", (u["id"],))
        if new:
            self.db.x("INSERT INTO sys_admins(uid,rights,since,by,display) VALUES(?,?,?,?,?)",
                      (u["id"], json.dumps(sorted(want)), time.time(), s.nick, u["nick"]))
        else:
            self.db.x("UPDATE sys_admins SET rights=? WHERE uid=?", (json.dumps(sorted(want)), u["id"]))
        if "server_admin" in m and bool(m["server_admin"]) != bool(u["admin"]):
            if not s.admin:
                return "Rasmiy serverda admin qilish uchun o'zingiz ham shu serverda admin bo'lishingiz kerak."
            if not m["server_admin"]:
                err = self.srv.protect(s, u["id"], demote=True)
                if err:
                    return err
            self.srv.set_admin(s, u["id"], bool(m["server_admin"]))
        self.srv.alog(s, "dev_sysadmin_" + ("add" if new else "change"), login, ",".join(sorted(want)))
        for o in self.srv.online_of(u["id"]):
            o.send({"t": "dev_rights", "rights": sorted(self.rights_of(o))})
            if new:
                o.send({"t": "admin_new", "nick": o.nick, "by": s.nick, "system": True})
        return ""

    def admin_remove(self, s, m):
        if not self.can(s, "sysadmins"):
            return "Tizim adminlarini faqat bosh ishlab chiquvchi yoki shu huquqi borlar o'chiradi."
        login = clean(m.get("login"), 20).lower()
        u = self.db.one("SELECT * FROM users WHERE login=?", (login,))
        if not u or u["root"]:
            return "Bunday tizim admini yo'q."
        row = self.db.one("SELECT rights FROM sys_admins WHERE uid=?", (u["id"],))
        if not row:
            return "Bunday tizim admini yo'q."
        if not s.root and not set(json.loads(row["rights"] or "[]")) <= self.rights_of(s):
            return "O'zingizdan ko'p huquqli odamni olib tashlay olmaysiz."
        self.db.x("DELETE FROM sys_admins WHERE uid=?", (u["id"],))
        if m.get("server_admin_too") and u["admin"] and s.admin:
            if not self.srv.protect(s, u["id"], demote=True):
                self.srv.set_admin(s, u["id"], False)
        self.srv.alog(s, "dev_sysadmin_remove", login)
        for o in self.srv.online_of(u["id"]):
            o.send({"t": "dev_rights", "rights": []})
        return ""

    def me_set(self, s, m):
        if not self.rights_of(s):
            return "Siz tizim admini emassiz."
        display, about = clean(m.get("display"), 40), clean(m.get("about"), 100)
        if s.root and not self.db.one("SELECT 1 FROM sys_admins WHERE uid=?", (s.uid,)):
            self.db.x("INSERT INTO sys_admins(uid,rights,since,by,display,about) VALUES(?,?,?,?,?,?)",
                      (s.uid, "[]", time.time(), s.nick, display, about))
        else:
            self.db.x("UPDATE sys_admins SET display=?, about=? WHERE uid=?", (display, about, s.uid))
        return ""

    def team_blob(self):
        """The team every program shows (Help menu): names and duties only, signed so nobody can fake it."""
        root = self.db.one("SELECT u.id, u.nick, a.display, a.about FROM users u LEFT JOIN sys_admins a ON a.uid=u.id "
                           "WHERE u.root=1")
        dev = {"name": (root["display"] or root["nick"]) if root else "",
               "role": (root["about"] if root and root["about"] else "Shams Talk muallifi va bosh ishlab chiquvchi")}
        admins = [{"name": a["display"] or a["nick"], "role": a["about"] or a["role"], "since": a["since"]}
                  for a in self.admins() if not (root and a["uid"] == root["id"])]
        data = json.dumps({"ts": time.time(), "dev": dev, "admins": admins}, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False)
        key = self.srv.directory.signer() if self.srv.directory else None
        if key is None:
            return None
        return {"data": data, "sig": base64.b64encode(key.sign(data.encode())).decode()}

    # ---------- suggestions and bug reports ----------
    def fb_send(self, s, m, uid=None, login="", nick=""):
        kind = m.get("kind") if m.get("kind") in FB_KINDS else "other"
        text = clean(m.get("text"), 2000)
        if len(text) < 3:
            return {"t": "fb_sent", "ok": False, "msg": "Xabarni yozing."}
        ticket = clean(m.get("ticket"), 64)
        since = time.time() - 86400
        if uid:
            n = self.db.one("SELECT COUNT(*) n FROM feedback WHERE ts>? AND uid=?", (since, uid))["n"]
        elif ticket:
            n = self.db.one("SELECT COUNT(*) n FROM feedback WHERE ts>? AND ticket=?", (since, ticket))["n"]
        else:  # neither an account nor a ticket: the address (a whole university may sit behind one, so only here)
            n = self.db.one("SELECT COUNT(*) n FROM feedback WHERE ts>? AND uid=0 AND ticket='' AND ip=?", (since, s.ip))["n"]
        if n >= FB_PER_DAY:
            return {"t": "fb_sent", "ok": False, "msg": "Bugun %d ta xabar yubordingiz. Ertaga yana yozishingiz mumkin." % FB_PER_DAY}
        logtxt = clean(m.get("log"), 30000) if kind == "bug" else ""
        cur = self.db.x("INSERT INTO feedback(kind,text,uid,login,nick,ticket,version,lang,os,server,ip,ts,log,test) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (kind, text, uid or 0, login, nick or clean(m.get("nick"), 40), ticket if not uid else "",
                         clean(m.get("version"), 20), clean(m.get("lang"), 8), clean(m.get("os"), 60),
                         clean(m.get("server"), 80), s.ip, time.time(), logtxt, clean(m.get("test"), 20)))
        log.info("feedback %d (%s)", cur.lastrowid, kind)
        for o in list(self.srv.sessions.values()):
            if o.authed and self.can(o, "feedback"):
                o.send({"t": "sys", "text": "Yangi %s keldi. Ko'rish: Ishlab chiquvchi paneli, Takliflar" % FB_KINDS[kind]})
        return {"t": "fb_sent", "ok": True, "id": cur.lastrowid, "msg": "Rahmat! Xabaringiz ishlab chiquvchilarga yetib bordi."}

    def fb_mine(self, uid, tickets):
        """A person's own messages with every reply; replies they see now become read."""
        rows = []
        if uid:
            rows += self.db.q("SELECT * FROM feedback WHERE uid=? ORDER BY ts DESC LIMIT 100", (uid,))
        for t in tickets[:50]:
            if t:
                rows += self.db.q("SELECT * FROM feedback WHERE ticket=? ORDER BY ts DESC", (t,))
        out = []
        for r in rows:
            msgs = [dict(x) for x in self.db.q("SELECT * FROM feedback_msgs WHERE fid=? ORDER BY ts", (r["id"],))]
            out.append({"id": r["id"], "kind": r["kind"], "text": r["text"], "ts": r["ts"], "status": r["status"],
                        "msgs": [{"dev": bool(x["dev"]), "author": x["author"], "text": x["text"], "ts": x["ts"],
                                  "new": bool(x["dev"] and not x["seen"])} for x in msgs]})
        out.sort(key=lambda f: (not any(x["new"] for x in f["msgs"]), -f["ts"]))
        return out

    def fb_seen(self, uid, tickets, fid):
        r = self.db.one("SELECT * FROM feedback WHERE id=?", (fid,))
        if r and ((uid and r["uid"] == uid) or (r["ticket"] and r["ticket"] in tickets)):
            self.db.x("UPDATE feedback_msgs SET seen=1 WHERE fid=? AND dev=1", (fid,))

    def fb_answer_by_user(self, uid, tickets, fid, text, nick):
        r = self.db.one("SELECT * FROM feedback WHERE id=?", (fid,))
        if not r or not ((uid and r["uid"] == uid) or (r["ticket"] and r["ticket"] in tickets)):
            return "Bunday xabar yo'q."
        text = clean(text, 2000)
        if not text:
            return "Javobni yozing."
        self.db.x("INSERT INTO feedback_msgs(fid,dev,author,text,ts) VALUES(?,0,?,?,?)", (fid, nick, text, time.time()))
        if r["status"] in ("qilindi", "rad etildi", "yopildi"):
            self.db.x("UPDATE feedback SET status='yangi' WHERE id=?", (fid,))
        return ""

    def unread_for(self, uid):
        if not uid:
            return 0
        return self.db.one("SELECT COUNT(*) n FROM feedback_msgs x JOIN feedback f ON f.id=x.fid "
                           "WHERE f.uid=? AND x.dev=1 AND x.seen=0", (uid,))["n"]

    def fb_list(self, m):
        which = m.get("which") or "open"
        q = "SELECT * FROM feedback WHERE dup_of=0"
        if which == "open":
            q += " AND status NOT IN ('qilindi','rad etildi','yopildi')"
        rows = self.db.q(q + " ORDER BY votes DESC, ts DESC LIMIT 500")
        out = []
        for r in rows:
            d = {k: r[k] for k in ("id", "kind", "text", "login", "nick", "version", "lang", "os", "server", "ts",
                                   "status", "votes", "test")}
            d["has_log"] = bool(r["log"])
            d["msgs"] = [dict(x) for x in self.db.q("SELECT dev, author, text, ts FROM feedback_msgs WHERE fid=? ORDER BY ts",
                                                    (r["id"],))]
            out.append(d)
        return {"t": "dev_feedback", "items": out}

    def fb_act(self, s, m):
        fid = int(m.get("id") or 0)
        r = self.db.one("SELECT * FROM feedback WHERE id=?", (fid,))
        if not r:
            return "Bunday xabar yo'q."
        act = m.get("act")
        if act == "reply":
            text = clean(m.get("text"), 4000)
            if not text:
                return "Javobni yozing."
            self.db.x("INSERT INTO feedback_msgs(fid,dev,author,text,ts) VALUES(?,1,?,?,?)", (fid, s.nick, text, time.time()))
            if r["status"] == "yangi":
                self.db.x("UPDATE feedback SET status=? WHERE id=?", ("ko'rib chiqilyapti", fid))
            self.tell_owner(r)
        elif act == "status" and m.get("status") in FB_STATUS:
            self.db.x("UPDATE feedback SET status=? WHERE id=?", (m["status"], fid))
            note = clean(m.get("text"), 1000)
            text = {"qilindi": "Holat: qilindi.", "rad etildi": "Holat: rad etildi.",
                    "ko'rib chiqilyapti": "Holat: ko'rib chiqilyapti."}.get(m["status"])
            if text:
                self.db.x("INSERT INTO feedback_msgs(fid,dev,author,text,ts) VALUES(?,1,?,?,?)",
                          (fid, s.nick, text + (" " + note if note else ""), time.time()))
                self.tell_owner(r)
        elif act == "merge":
            into = int(m.get("into") or 0)
            t = self.db.one("SELECT * FROM feedback WHERE id=? AND dup_of=0", (into,))
            if not t or into == fid:
                return "Qaysi xabar bilan birlashtirish kerak? Uning raqamini yozing."
            self.db.x("UPDATE feedback SET dup_of=? WHERE id=?", (into, fid))
            self.db.x("UPDATE feedback SET votes=votes+? WHERE id=?", (r["votes"], into))
        elif act == "log":
            return {"t": "dev_fb_log", "id": fid, "log": r["log"]}
        else:
            return "?"
        self.srv.alog(s, "dev_feedback_" + act, str(fid))
        return ""

    def tell_owner(self, r):
        """A reply is only a short note while the person is on the official server; the text is in their messages."""
        if r["uid"]:
            for o in self.srv.online_of(r["uid"]):
                o.send({"t": "sys", "text": "Taklifingizga javob keldi. Ko'rish: Yordam menyusi, Mening xabarlarim"})

    # ---------- announcements ----------
    def announce(self, s, m):
        target = m.get("target") if m.get("target") in ("all", "owners", "server") else "all"
        uz, ru, en = clean(m.get("uz"), 1500), clean(m.get("ru"), 1500), clean(m.get("en"), 1500)
        if not uz:
            return {"t": "err", "msg": "E'lon matnini yozing."}
        key = clean(m.get("server"), 140).lower() if target == "server" else ""
        cur = self.db.x("INSERT INTO announcements(target,uz,ru,en,ts,by,server) VALUES(?,?,?,?,?,?,?)",
                        (target, uz, ru, en, time.time(), s.nick, key))
        n = 0
        if target == "all":
            for o in list(self.srv.sessions.values()):
                if o.authed:
                    o.send(self.ann_msg(cur.lastrowid, uz, ru, en))
                    if o.uid:
                        self.db.x("INSERT OR IGNORE INTO ann_seen(aid,who) VALUES(?,?)", (cur.lastrowid, "u%d" % o.uid))
                    n += 1
        self.db.x("UPDATE announcements SET delivered=? WHERE id=?", (n, cur.lastrowid))
        self.srv.alog(s, "dev_announce_" + target, key, uz[:80])
        return {"t": "ok", "msg": ("E'lon yuborildi: %d kishiga" % n) if target == "all" else
                "E'lon saqlandi: server egalari serveri keyingi safar rasmiy serverga xabar berganda oladi."}

    @staticmethod
    def ann_msg(aid, uz, ru, en):
        return {"t": "sys", "text": "Shams Talk e'loni: " + uz, "text_ru": ("Объявление Shams Talk: " + ru) if ru else "",
                "text_en": ("Shams Talk announcement: " + en) if en else "", "announce": aid}

    def on_login_announcements(self, s):
        """An announcement made in the last 30 days reaches a person who was away, once."""
        if not s.uid:
            return
        rows = self.db.q("SELECT * FROM announcements WHERE target='all' AND ts>? AND id NOT IN "
                         "(SELECT aid FROM ann_seen WHERE who=?) ORDER BY ts", (time.time() - 30 * 86400, "u%d" % s.uid))
        for r in rows:
            s.send(self.ann_msg(r["id"], r["uz"], r["ru"], r["en"]))
            self.db.x("INSERT OR IGNORE INTO ann_seen(aid,who) VALUES(?,?)", (r["id"], "u%d" % s.uid))
            self.db.x("UPDATE announcements SET delivered=delivered+1 WHERE id=?", (r["id"],))
        n = self.unread_for(s.uid)
        if n:
            s.send({"t": "sys", "text": "Takliflaringizga %d ta yangi javob bor. Ko'rish: Yordam menyusi, Mening xabarlarim" % n})

    def owner_notices(self, key):
        """Given to an open server in the answer to its announcement: what its administrators should read."""
        rows = self.db.q("SELECT * FROM announcements WHERE ((target='owners') OR (target='server' AND server=?)) AND ts>? "
                         "AND id NOT IN (SELECT aid FROM ann_seen WHERE who=?) ORDER BY ts",
                         (key, time.time() - 30 * 86400, "s" + key))
        out = []
        for r in rows:
            out.append({"id": r["id"], "uz": r["uz"], "ru": r["ru"], "en": r["en"], "ts": r["ts"]})
            self.db.x("INSERT OR IGNORE INTO ann_seen(aid,who) VALUES(?,?)", (r["id"], "s" + key))
            self.db.x("UPDATE announcements SET delivered=delivered+1 WHERE id=?", (r["id"],))
        return out

    def announcements(self):
        return [dict(r) for r in self.db.q("SELECT * FROM announcements ORDER BY ts DESC LIMIT 100")]

    # ---------- releases (signed on the developer's computer) ----------
    def info_file(self, channel):
        return os.path.join(self.upd, "update.json" if channel == "all" else "update_test.json")

    def read_info(self, channel):
        try:
            with open(self.info_file(channel), encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return None

    def release_state(self):
        def ver(ch):
            i = self.read_info(ch)
            return i.get("version") if i else ""
        on = {}
        for o in self.srv.sessions.values():
            if o.authed and o.client_version:
                on[o.client_version] = on.get(o.client_version, 0) + 1
        pend = [dict(r) for r in self.db.q("SELECT * FROM releases WHERE state='pending' ORDER BY ts DESC")]
        return {"all": ver("all"), "test": ver("test"), "online": on, "pending": pend,
                "testers": self.db.one("SELECT COUNT(*) n FROM testers WHERE state='ok'")["n"],
                "prev": bool(os.path.exists(os.path.join(self.upd, "update_prev.json")))}

    def release_uploaded(self, rid, path, name, size, s):
        """A setup file came through the transfer link (purpose release): it waits for its signature."""
        dst = os.path.join(self.upd, "pending", rid)
        shutil.move(path, dst)
        self.db.x("INSERT INTO releases(id,version,size,name,notes,notes_ru,auto,channel,by,ts,state) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (rid, "", size, name, "", "", 0, "all", s.nick if s else "", time.time(),
                                                    "pending"))

    def release_meta(self, s, m):
        rid = clean(m.get("id"), 40)
        if not self.db.one("SELECT 1 FROM releases WHERE id=? AND state='pending'", (rid,)):
            return "Bunday tayyorlangan reliz yo'q."
        self.db.x("UPDATE releases SET version=?, notes=?, notes_ru=?, auto=?, channel=? WHERE id=?",
                  (clean(m.get("version"), 20), clean(m.get("notes"), 4000), clean(m.get("notes_ru"), 4000),
                   int(bool(m.get("auto"))), "test" if m.get("channel") == "test" else "all", rid))
        self.srv.alog(s, "dev_release_prepare", clean(m.get("version"), 20))
        return ""

    def release_publish(self, s, m):
        """The signature made on the developer's computer arrives with the fields it covers; the server checks it
        with the public key before anything is published."""
        from trust import update_ok
        rid = clean(m.get("id"), 40)
        r = self.db.one("SELECT * FROM releases WHERE id=? AND state='pending'", (rid,))
        if not r:
            return "Bunday tayyorlangan reliz yo'q."
        path = os.path.join(self.upd, "pending", rid)
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        info = {"version": clean(m.get("version"), 20), "sha256": h.hexdigest(), "size": os.path.getsize(path),
                "auto": bool(m.get("auto")), "notes": clean(m.get("notes"), 4000), "notes_ru": clean(m.get("notes_ru"), 4000),
                "sig": clean(m.get("sig"), 200)}
        if not update_ok(info):
            return "Imzo mos kelmadi: reliz e'lon qilinmadi."
        channel = "test" if m.get("channel") == "test" else "all"
        fname = "ShamsTalk_Setup_%s.exe" % info["version"]
        shutil.move(path, os.path.join(self.upd, fname))
        if channel == "all" and os.path.exists(self.info_file("all")):
            shutil.copy2(self.info_file("all"), os.path.join(self.upd, "update_prev.json"))
        info["file"] = fname
        self.write_info(channel, info)
        self.db.x("UPDATE releases SET state=?, version=?, channel=? WHERE id=?", ("published", info["version"], channel, rid))
        self.cleanup()
        self.srv.alog(s, "dev_release_publish_" + channel, info["version"])
        return ""

    def write_info(self, channel, info):
        tmp = self.info_file(channel) + ".new"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(info, fh, ensure_ascii=False)
        os.replace(tmp, self.info_file(channel))

    def release_promote(self, s):
        """The tested version goes to everybody: the same signed file, nothing is built or signed again."""
        info = self.read_info("test")
        if not info:
            return "Sinovdagi versiya yo'q."
        if os.path.exists(self.info_file("all")):
            shutil.copy2(self.info_file("all"), os.path.join(self.upd, "update_prev.json"))
        self.write_info("all", info)
        os.remove(self.info_file("test"))
        self.srv.alog(s, "dev_release_promote", info.get("version", ""))
        return ""

    def release_stop_test(self, s):
        if os.path.exists(self.info_file("test")):
            os.remove(self.info_file("test"))
        self.cleanup()
        self.srv.alog(s, "dev_release_stop_test")
        return ""

    def release_back(self, s):
        """Stops offering a bad version: the previous signed list comes back (programs never go down a version)."""
        prev = os.path.join(self.upd, "update_prev.json")
        if not os.path.exists(prev):
            return "Oldingi e'lon saqlanmagan."
        os.replace(prev, self.info_file("all"))
        self.srv.alog(s, "dev_release_back")
        return ""

    def release_drop(self, s, m):
        rid = clean(m.get("id"), 40)
        try:
            os.remove(os.path.join(self.upd, "pending", rid))
        except OSError:
            pass
        self.db.x("UPDATE releases SET state='dropped' WHERE id=?", (rid,))
        return ""

    def cleanup(self):
        keep = set()
        for ch in ("all", "test"):
            i = self.read_info(ch)
            if i:
                keep.add(i.get("file"))
        i = None
        try:
            with open(os.path.join(self.upd, "update_prev.json"), encoding="utf-8") as fh:
                i = json.load(fh)
        except Exception:
            pass
        if i:
            keep.add(i.get("file"))
        for f in os.listdir(self.upd):
            if f.startswith("ShamsTalk_Setup_") and f.endswith(".exe") and f not in keep:
                try:
                    os.remove(os.path.join(self.upd, f))
                except OSError:
                    pass

    # ---------- testers ----------
    def is_tester(self, s):
        return bool(s.uid) and bool(self.db.one("SELECT 1 FROM testers WHERE uid=? AND state='ok'", (s.uid,)))

    def tester_request(self, s, on):
        if not s.uid:
            return "Sinovchi bo'lish uchun rasmiy serverda ro'yxatdan o'tgan bo'lishingiz kerak."
        if on:
            r = self.db.one("SELECT state FROM testers WHERE uid=?", (s.uid,))
            if not r:
                self.db.x("INSERT INTO testers(uid,state,ts) VALUES(?,?,?)", (s.uid, "asked", time.time()))
                for o in list(self.srv.sessions.values()):
                    if o.authed and self.can(o, "testers"):
                        o.send({"t": "sys", "text": "%s sinovchi bo'lishni so'radi. Ishlab chiquvchi paneli, Sinovchilar" % s.nick})
                return "So'rovingiz yuborildi. Tasdiqlangach sinov versiyalari keladi."
            return "Siz sinovchisiz." if r["state"] == "ok" else "So'rovingiz ko'rib chiqilyapti."
        self.db.x("DELETE FROM testers WHERE uid=?", (s.uid,))
        return "Sinov versiyalari endi kelmaydi."

    def testers(self):
        return [dict(r) for r in self.db.q("SELECT t.uid, t.state, t.ts, u.login, u.nick FROM testers t JOIN users u ON u.id=t.uid "
                                           "ORDER BY t.state, t.ts")]

    def tester_act(self, s, m):
        login = clean(m.get("login"), 20).lower()
        u = self.db.one("SELECT id FROM users WHERE login=?", (login,))
        if not u:
            return "Rasmiy serverda bunday hisob yo'q."
        act = m.get("act")
        if act in ("approve", "add"):
            self.db.x("INSERT OR REPLACE INTO testers(uid,state,ts) VALUES(?,?,?)", (u["id"], "ok", time.time()))
            for o in self.srv.online_of(u["id"]):
                o.send({"t": "sys", "text": "Siz sinovchi bo'ldingiz: endi sinov versiyalari ham keladi."})
        elif act == "remove":
            self.db.x("DELETE FROM testers WHERE uid=?", (u["id"],))
        self.srv.alog(s, "dev_tester_" + str(act), login)
        return ""

    # ---------- the server itself ----------
    def log_tail(self, n=500):
        p = os.path.join(self.data, "logs", "server.log")
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                return [x.rstrip() for x in fh.readlines()[-n:]]
        except OSError:
            return []

    def dev_log(self):
        return [dict(r) for r in self.db.q("SELECT * FROM admin_log WHERE action LIKE 'dev_%' OR action LIKE 'open_server_%' "
                                           "ORDER BY id DESC LIMIT 300")]

    def stats(self):
        self.save_stats()
        return [dict(r) for r in self.db.q("SELECT * FROM stats_daily ORDER BY day DESC LIMIT 365")]


def role_text(rights):
    rights = set(rights)
    if set(RIGHTS) <= rights | {"view"}:
        return "tizim administratori"
    for k, t in ROLE_OF:
        if k in rights:
            return t
    return "tizim administratori"


def srv_version():
    import shams_server
    return shams_server.VERSION
