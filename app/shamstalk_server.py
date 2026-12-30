#!/usr/bin/env python3
"""shamstalk-server: runs and manages a Shams Talk server. Commands and options are English in every language;
what is printed follows the language chosen in setup (or --lang)."""
import base64
import getpass
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
sys.path.insert(0, HERE)
import srvconf  # noqa: E402
import srvtext  # noqa: E402
from srvtext import T  # noqa: E402

SERVICE = "shamstalk-server"
APP_DIR = "/opt/shamstalk-server"
LINUX = sys.platform.startswith("linux")
# NumPy 2.4 and newer need SSE4.2 and POPCNT (x86-64-v2); a VPS's plain virtual processor often hides them,
# and then the server stops at "NumPy was built with baseline optimizations". There NumPy 2.3 is put instead.
OLD_CPU_PIN = "numpy<2.4"


def cpu_old():
    if not LINUX:
        return False
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as fh:
            info = fh.read()
    except OSError:
        return False
    if not re.search(r"^flags\s*:", info, re.M):  # not an x86 processor: nothing to say
        return False
    return not (re.search(r"\bsse4_2\b", info) and re.search(r"\bpopcnt\b", info))


def pip_install(req):
    """The libraries of requirements.txt; on an old processor NumPy is held below 2.4 (and taken down if it is
    newer)."""
    cmd = [os.path.join(APP_DIR, "venv", "bin", "pip"), "install", "-q", "-r", req]
    if cpu_old():
        cons = os.path.join(APP_DIR, "constraints.txt")
        with open(cons, "w", encoding="utf-8") as fh:
            fh.write(OLD_CPU_PIN + "\n")
        cmd += ["-c", cons]
        out(T("This processor has no SSE4.2 or POPCNT: NumPy 2.3 is used (newer NumPy needs them)."))
    return subprocess.run(cmd).returncode


def my_version():
    """The server's version read from its file: the update must work even when a library (NumPy) is broken."""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, "shams_server.py"), encoding="utf-8") as fh:
            m = re.search(r'^VERSION = "([^"]+)"', fh.read(), re.M)
        if m:
            return m.group(1)
    except OSError:
        pass
    from shams_server import VERSION
    return VERSION


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])
LOGIN_RE = re.compile(r"^[a-z0-9_а-яёўқғҳ]{3,20}$")


def out(*a):
    print(*a, flush=True)


# ---------- questions: plain lines, the default in brackets, Enter takes it ----------
def ask(q, default=""):
    try:
        a = input("%s [%s]: " % (T(q), default) if default != "" else "%s: " % T(q)).strip()
    except EOFError:
        a = ""
    return a or str(default)


def ask_int(q, default, lo=1, hi=65535):
    while True:
        a = ask(q, default)
        if a.isdigit() and lo <= int(a) <= hi:
            return int(a)
        out(T("Type a number"), "%d-%d" % (lo, hi))


def ask_yes(q, default=False):
    """y/n in every language; in Uzbek h (ha) and y (yo'q), in Russian д/н too."""
    uz = srvtext.LANG == "uz"
    d = (T("yes") if default else T("no"))
    while True:
        try:
            a = input("%s (%s) [%s]: " % (T(q), T("y/n"), d)).strip().lower()
        except EOFError:
            a = ""
        if not a:
            return default
        if a in ("h", "ha", "yes", "д", "да") or (a == "y" and not uz):
            return True
        if a in ("n", "no", "yo'q", "yoq", "н", "нет") or (a == "y" and uz):
            return False
        out(T("Answer y or n"))


def ask_secret(q):
    try:
        a = getpass.getpass("%s: " % T(q))
    except EOFError:
        a = ""
    return a.strip()


def ask_lang(default="en"):
    out(T("Language / Til / Язык") + ":")
    for i, (_, name) in enumerate(srvtext.LANGS, 1):
        out("  %d) %s" % (i, name))
    codes = [c for c, _ in srvtext.LANGS]
    n = ask_int("", codes.index(default) + 1 if default in codes else 1, 1, len(codes))
    return codes[n - 1]


# ---------- helpers ----------
def owner_fix(path):
    """Files written by root in the data folder stay readable by the server's own user."""
    if not LINUX or os.geteuid() != 0:
        return
    st = os.stat(os.path.dirname(os.path.abspath(path)) if os.path.isfile(path) else path)
    for root, dirs, files in os.walk(path) if os.path.isdir(path) else [(os.path.dirname(path), [], [os.path.basename(path)])]:
        for n in dirs + files:
            try:
                os.chown(os.path.join(root, n), st.st_uid, st.st_gid)
            except OSError:
                pass


def need_root():
    if LINUX and os.geteuid() != 0 and os.path.isdir(APP_DIR):
        out(T("This needs root: run it with sudo"))
        sys.exit(1)


def service_installed():
    if LINUX:
        return os.path.exists("/etc/systemd/system/%s.service" % SERVICE)
    return os.name == "nt"  # on Windows the server window starts and stops it


def running(c):
    try:
        with open(os.path.join(c.dir, "status.json"), encoding="utf-8") as fh:
            st = json.load(fh)
        return bool(st.get("running")) and time.time() - st.get("ts", 0) < 40
    except Exception:
        return False


def start_detached(c):
    """Windows: the server runs as its own hidden process; closing the window does not stop it."""
    if getattr(sys, "frozen", False):
        args = [os.path.join(HERE, "shamstalk-server.exe"), "run", "--wd", c.dir]
    else:
        args = [sys.executable, os.path.abspath(__file__), "run", "--wd", c.dir]
    subprocess.Popen(args, creationflags=0x08000000 | 0x00000008, close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def stop_server(c, wait=15):
    """A request file: the server saves where everybody stands and stops by itself."""
    open(os.path.join(c.dir, "stop.request"), "w").close()
    end = time.time() + wait
    while time.time() < end and running(c):
        time.sleep(0.5)
    try:
        os.remove(os.path.join(c.dir, "stop.request"))
    except OSError:
        pass


def service(action):
    """start, stop or restart the server; False when there is no way to."""
    if not service_installed():
        return False
    if LINUX:
        subprocess.run(["systemctl", action, SERVICE])
    else:
        c = srvconf.conf()
        if action in ("stop", "restart") and running(c):
            stop_server(c)
        if action in ("start", "restart"):
            start_detached(c)
    return True


def fingerprint(c):
    import shams_server
    shams_server.make_cert(c.dir)  # a server set up by hand gets its certificate here
    owner_fix(c.dir)
    return shams_server.fingerprint(c.dir)


def link(c, host=None):
    host = host or c.get("public_host") or "?"
    return "shams://%s:%d/%s" % (host, c.port, fingerprint(c))


def official_ask(c, msg, want):
    import asyncio
    import directory
    return asyncio.run(directory.ask_official(c, msg, want, 20))


def outside_ip(c):
    try:
        return official_ask(c, {"t": "dir_probe", "port": c.port}, "dir_probe").get("ip", "")
    except Exception:
        return ""


def port_check(c):
    out(T("Checking from the internet whether port %s is open...") % c.port)
    try:
        m = official_ask(c, {"t": "dir_probe", "port": c.port}, "dir_probe")
    except Exception:
        out(T("The official server could not be asked, the port was not checked."))
        return
    if m.get("ok") and m.get("pin") == fingerprint(c):
        out(T("The port is open: people can connect."))
    else:
        out(T("The port is NOT reachable from the internet. Open %s TCP and UDP in the firewall and in your provider's panel "
              "(Hetzner, Timeweb, Aeza and others have an outside firewall), or on your router for a home computer.") % c.port)


def show_key(c):
    host = c.get("public_host") or "?"
    out("%s: %s   %s: %d" % (T("Address"), host, T("Port"), c.port))
    out("%s: %s" % (T("Link"), link(c, host)))
    out(T("Send your friends the address and the port, or the link."))


def db(c):
    import shams_server
    return shams_server.DB(os.path.join(c.dir, "shams.db"))


def set_setting(d, k, v):
    d.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, json.dumps(v)))


def get_setting(d, k, default):
    r = d.one("SELECT v FROM settings WHERE k=?", (k,))
    try:
        return json.loads(r["v"]) if r else default
    except ValueError:
        return default


# ---------- tokens ----------
def token_result(svc, r):
    return T({("yam", "ok"): "Yandex Music connected", ("yam", "bad"): "Yandex Music: the token is wrong",
              ("yam", "noplus"): "Yandex Music connected, but there is no Yandex Plus (songs will be 30 seconds long)",
              ("vk", "ok"): "VK connected", ("vk", "bad"): "VK: the token is wrong"}[(svc, r)])


def tokens(c, only=None, first=False):
    from media_services import Services
    cfg = load_tokens(c)
    sv = Services.__new__(Services)  # only its token check is used here
    out(T("Room computer tokens. Without them room files, links and radio still work."))
    for svc, label in (("yam", "Yandex Music"), ("vk", "VK")):
        if only and svc != only:
            continue
        have = bool((cfg.get(svc) or {}).get("token"))
        if not first:
            out(T("%s: %s" % (label, "token set" if have else "no token")))
        q = "%s token (press Enter if you have none)" % label if first or not have else \
            "%s token (Enter keeps it, - removes it)" % label
        while True:
            tok = ask_secret(q)
            if not tok:
                out(T("Kept") if have else "")
                break
            if tok == "-":
                cfg.pop(svc, None)
                out(T("Removed"))
                break
            out(T("Checking the token..."))
            r = sv.check_token(svc, tok)
            out(token_result(svc, r))
            if r != "bad":
                cfg[svc] = {"token": tok}
                break
            q = "Type it again or press Enter to skip"
    save_tokens(c, cfg)
    out(T("Tokens saved. The server takes them at once, nothing restarts."))


# ---------- setup ----------
def apply_setup(c, v, d=None):
    """Writes what the setup questions (or the Windows window) asked: the database part and the ini file."""
    import shams_server
    d = d or db(c)
    for k, key in (("server_name", "name"), ("max_users", "max_users"), ("guest_allowed", "guest_allowed"),
                   ("listed", "listed")):
        if key in v:
            set_setting(d, k, (v[key] or "Shams Talk") if k == "server_name" else int(v[key]))
    room = clean_room(v.get("room") or "")
    if room:  # the main room: its name as the owner gave it; the description that came with "Shams xonasi" goes
        d.x("UPDATE rooms SET name=?, descr=CASE WHEN descr='Asosiy umumiy xona' THEN '' ELSE descr END WHERE id=1",
            (room,))
        set_setting(d, "main_room_named", 1)
    admin = (v.get("admin") or "").strip().lower()
    if admin and v.get("password") and not d.one("SELECT 1 FROM users WHERE login=?", (admin,)):
        no_root = not d.one("SELECT 1 FROM users WHERE root=1")
        d.x("INSERT INTO users(id,login,nick,pw,admin,created,root) VALUES(?,?,?,?,1,?,?)",
            (d.new_id("users"), admin, v.get("nick") or admin, shams_server.hash_pw(v["password"]), time.time(),
             int(no_root)))
    c.save()
    shams_server.make_cert(c.dir)
    owner_fix(c.dir)


def load_tokens(c):
    try:
        with open(os.path.join(c.dir, "services.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def save_tokens(c, cfg):
    """Only the server's own user can read the file; it is never logged."""
    path = os.path.join(c.dir, "services.json")
    old = os.umask(0o077) if hasattr(os, "umask") else None
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        os.replace(path + ".tmp", path)
    finally:
        if old is not None:
            os.umask(old)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    owner_fix(path)


def clean_room(name):
    """A room name as the server takes it: one line, 2-40 characters."""
    name = " ".join(str(name).split())[:40]
    return name if len(name) >= 2 else ""


def main_room_name(d):
    r = d.one("SELECT name FROM rooms WHERE id=1")
    return r["name"] if r else ""


def setup(c, a):
    import shams_server
    yes = a.get("yes")
    lang = a.get("lang") or (c.get("lang") if os.path.exists(c.path) and yes else None)
    if not lang and not yes:
        lang = ask_lang(c.get("lang"))
    srvtext.set_lang(lang or "en")
    c.set(lang=srvtext.LANG)
    d = db(c)
    name0 = get_setting(d, "server_name", "Shams Talk")
    if not yes:
        out(T("Shams Talk server setup. Press Enter to take the answer in brackets."))
    name = a.get("name") or (name0 if yes else ask("Server name", name0 if name0 != "Shams Talk" else ""))
    room0 = main_room_name(d)
    if room0 == "Shams xonasi" or not room0:  # not named yet: the server's name is offered
        room0 = name
    room = clean_room(a.get("room") or "")
    while not room:
        room = room0 if yes else clean_room(ask("Main room name", room0))
        if not room:
            out(T("The room name must be 2-40 characters"))
            if yes:
                room = "Shams Talk"
    port = int(a.get("port") or (c.port if yes else ask_int("Port (TCP and UDP)", c.port)))
    udp = 0
    if not yes and ask_yes("A separate UDP port?", c.int("udp_port") not in (0, port)):
        udp = ask_int("UDP port", c.int("udp_port") or port + 1)
    c.set(port=port, udp_port=udp)
    host = a.get("host") or c.get("public_host")
    if not host:
        out(T("Finding the outside address..."))
        host = outside_ip(c)
    if not yes:
        host = ask("Address people will type (domain or outside IP)", host)
    c.set(public_host=host.strip().lower())
    maxu = get_setting(d, "max_users", 100)
    guests = get_setting(d, "guest_allowed", 1)
    listed = get_setting(d, "listed", 0)
    if not yes:
        maxu = ask_int("How many people at most", maxu if maxu != 300 else 100, 1, 100000)
        guests = int(ask_yes("May guests come in without an account?", bool(guests)))
    admin, nick, pw, shown = a.get("admin", ""), "", "", False
    if not yes:
        while True:
            admin = ask("First administrator login (Enter: none, register later with the admin code)").lower()
            if not admin or LOGIN_RE.match(admin):
                break
            out(T("This login is not allowed: 3-20 letters, digits or _"))
    if admin and d.one("SELECT 1 FROM users WHERE login=?", (admin,)):
        out(T("This login already exists, it stays as it is"))
        admin = ""
    if admin:
        if yes:
            import secrets
            pw, shown, nick = secrets.token_urlsafe(12), True, admin
        else:
            nick = ask("Administrator name seen by others", admin)
            while True:
                pw = ask_secret("Administrator password (at least 8 characters, not shown)")
                if len(pw) < 8:
                    out(T("The password is too short, at least 8 characters"))
                    continue
                if ask_secret("Password again") != pw:
                    out(T("The passwords differ, try again"))
                    continue
                out(T("Password accepted"))
                break
    if not yes:
        listed = int(ask_yes("Show this server in the list of open servers? (its address becomes visible to everyone)",
                             bool(listed)))
    apply_setup(c, {"name": name, "room": room, "max_users": maxu, "guest_allowed": guests, "listed": listed, "admin": admin,
                    "nick": nick, "password": pw}, d)
    if admin:
        out(T("Administrator created"), admin)
        if shown:
            out("%s: %s" % (T("Administrator password (shown only now, write it down)"), pw))
    out(T("Settings saved."))
    if not yes:
        tokens(c, first=True)
    out("")
    show_key(c)
    out("%s: %s" % (T("Certificate fingerprint (technical)"), fingerprint(c)))
    if service_installed():
        out(T("Restarting..."))
        service("restart")
        time.sleep(3)
        port_check(c)


# ---------- the other commands ----------
def status(c):
    st = {}
    try:
        with open(os.path.join(c.dir, "status.json"), encoding="utf-8") as fh:
            st = json.load(fh)
    except Exception:
        pass
    running = bool(st.get("running")) and time.time() - st.get("ts", 0) < 60
    out("%s: %s, %s" % (T("Server"), st.get("name") or "Shams Talk", T("running") if running else T("stopped")))
    if st:
        out("%s: %s" % (T("Version"), st.get("version", "")))
    if running:
        up = int(time.time() - st.get("started", time.time()))
        out("%s: %dd %dh %dm" % (T("Up for"), up // 86400, up % 86400 // 3600, up % 3600 // 60))
        out("%s: %d, %s: %d" % (T("Online now"), st.get("online", 0), T("Most at once"), st.get("peak", 0)))
        out("%s: %d, %s: %d" % (T("Rooms"), st.get("rooms", 0), T("Accounts"), st.get("accounts", 0)))
        if st.get("listed"):
            out("%s: %s" % (T("Open servers list"), T("listed") if st.get("listed_state") == "ok" else st.get("listed_state") or "..."))
        else:
            out("%s: %s" % (T("Open servers list"), T("not listed")))
        if st.get("new_version"):
            out("%s: %s. %s" % (T("A new server version is available"), st["new_version"],
                                T("Update: sudo shamstalk-server update") if LINUX else T("Update: the Updates button in the server window")))
    out("%s: %s, %s: %.1f GB" % (T("Port"), c.port, T("Free disk space"), shutil.disk_usage(c.dir).free / 1024 ** 3))
    out("%s: %s" % (T("Data folder"), c.dir))


def admin_code(c):
    import secrets
    p = os.path.join(c.dir, "admin_code.txt")
    code = secrets.token_hex(5).upper()
    with open(p, "w") as fh:
        fh.write(code + "\n")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    owner_fix(p)
    out("%s: %s" % (T("New first administrator code"), code))
    out(T("Register in Shams Talk with this code in the Admin code field. It works once."))


SKIP = ("tmp", "logs", "status.json", "status.json.tmp")


def backup(c, path=None):
    """The data folder in one archive; the database is copied safely even while the server runs."""
    path = os.path.abspath(path or "shamstalk-backup-%s.tar.gz" % time.strftime("%Y%m%d-%H%M"))
    tmp = tempfile.mkdtemp()
    try:
        src = sqlite3.connect(os.path.join(c.dir, "shams.db"))
        dst = sqlite3.connect(os.path.join(tmp, "shams.db"))
        src.backup(dst)
        dst.close()
        src.close()
        with tarfile.open(path, "w:gz") as t:
            t.add(os.path.join(tmp, "shams.db"), "shamstalk/shams.db")
            for n in os.listdir(c.dir):
                if n in SKIP or n.startswith("shams.db") or n.endswith(".old"):
                    continue
                t.add(os.path.join(c.dir, n), "shamstalk/" + n)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        os.chmod(path, 0o600)  # the certificate key and the tokens are inside
    except OSError:
        pass
    out("%s: %s (%.1f MB)" % (T("Backup written"), path, os.path.getsize(path) / 2 ** 20))


def restore(c, path):
    need_root()
    with tarfile.open(path, "r:gz") as t:
        names = t.getnames()
        if "shamstalk/shams.db" not in names or any(n.startswith("/") or ".." in n.split("/") for n in names):
            out(T("Not a Shams Talk backup"))
            sys.exit(1)
        keep = c.dir.rstrip("/\\") + ".old-" + time.strftime("%Y%m%d-%H%M%S")
        if not ask_yes(T("Restore from %s? The current data is kept aside in %s.") % (path, keep), True):
            return
        service("stop")
        if os.path.exists(c.dir):
            os.rename(c.dir, keep)
        tmp = tempfile.mkdtemp(dir=os.path.dirname(c.dir) or None)
        t.extractall(tmp)
    shutil.move(os.path.join(tmp, "shamstalk"), c.dir)
    shutil.rmtree(tmp, ignore_errors=True)
    if os.path.exists(keep):  # the owner of the old folder owns the new one
        try:
            st = os.stat(keep)
            os.chown(c.dir, st.st_uid, st.st_gid)
        except (OSError, AttributeError):
            pass
    owner_fix(c.dir)
    out(T("Restored. Starting the server."))
    service("start")


def show_log(c, n=50):
    p = os.path.join(c.dir, "logs", "server.log")
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        lines = []
    for ln in lines[-n:]:
        print(ln.rstrip(), flush=True)


def restart():
    need_root()
    out(T("Restarting..."))
    if service("restart"):
        out(T("Done"))
    else:
        out(T("No service is installed: start the server with: shamstalk-server run"))


def http_get(url, timeout=60):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "shamstalk-server", "Accept": "application/octet-stream"})
    return urllib.request.urlopen(req, timeout=timeout)  # GitHub sends the file through a redirect


def fetch_update(c, kind=None):
    """The newest signed package from GitHub Releases: (version, downloaded file) or (None, reason).
    The list is signed with our key; the file must match the signed sha256 and size."""
    import hashlib
    VERSION = my_version()
    from trust import UPDATE_PUB, canon, check
    url = c.get("update_url")
    if not url:
        return None, "The update address is not set yet."
    kind = kind or ("linux-x64" if LINUX else "windows-x64")
    with http_get(url, 30) as r:
        info = json.loads(r.read(1 << 20).decode())
    pkg = (info.get("packages") or {}).get(kind) or {}
    signed = {"version": info.get("version"), "kind": kind, "sha256": pkg.get("sha256"), "size": pkg.get("size")}
    if not pkg.get("url") or not check(UPDATE_PUB, canon(signed), pkg.get("sig", "")):
        return None, "The signature is wrong: the update was refused"
    if vtuple(info["version"]) <= vtuple(VERSION):
        return None, "You have the newest version"
    out(T("New version %s: downloading") % info["version"])
    tmp = tempfile.mkdtemp()
    f = os.path.join(tmp, os.path.basename(pkg["url"].split("?")[0]) or "package")
    h = hashlib.sha256()
    with http_get(pkg["url"]) as r, open(f, "wb") as fh:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            fh.write(b)
            if fh.tell() > pkg["size"]:
                break
    if h.hexdigest() != pkg["sha256"] or os.path.getsize(f) != pkg["size"]:
        shutil.rmtree(tmp, ignore_errors=True)
        return None, "The file is damaged: the update was refused"
    return info["version"], f


def update(c):
    """Takes a new server version from GitHub Releases. Without our signature nothing is changed."""
    VERSION = my_version()
    if LINUX:
        need_root()
    out(T("Checking for a new server version..."))
    ver, f = fetch_update(c)
    if not ver:
        out("%s, %s" % (T(f), VERSION) if f == "You have the newest version" else T(f))
        if f != "You have the newest version":
            sys.exit(1)
        return
    tmp = os.path.dirname(f)
    if not LINUX:  # Windows: the signed installer replaces the program and stops the server itself
        subprocess.Popen([f])
        out(T("The installer of version %s was started.") % ver)
        return
    with tarfile.open(f) as t:
        for m in t.getmembers():
            if m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                out(T("The file is damaged: the update was refused"))
                sys.exit(1)
        t.extractall(tmp)
    old = APP_DIR + ".old"
    shutil.rmtree(old, ignore_errors=True)
    shutil.copytree(os.path.join(APP_DIR, "app"), old)
    src = os.path.join(tmp, "shamstalk-server", "app")
    for n in os.listdir(src):
        shutil.copy2(os.path.join(src, n), os.path.join(APP_DIR, "app", n))
    req = os.path.join(tmp, "shamstalk-server", "requirements.txt")
    if os.path.exists(req):
        shutil.copy2(req, os.path.join(APP_DIR, "requirements.txt"))
        pip_install(req)
    shutil.rmtree(tmp, ignore_errors=True)
    unit_caps()
    service("restart")
    out(T("Updated to %s. A copy of the old version: %s") % (ver, old))


UNIT_CAPS = ["ProtectHome=read-only", "AmbientCapabilities=CAP_DAC_READ_SEARCH", "CapabilityBoundingSet=CAP_DAC_READ_SEARCH"]


def unit_caps(path=None):
    """Servers installed before 2.0 get the read-only right for music folders (u+) with the update."""
    path = path or "/etc/systemd/system/%s.service" % SERVICE
    try:
        lines = open(path).read().split("\n")
    except OSError:
        return
    lines = [ln for ln in lines if not ln.startswith(("ProtectHome=", "AmbientCapabilities=", "CapabilityBoundingSet="))]
    i = next((k for k, ln in enumerate(lines) if ln.startswith("ReadWritePaths=")), None)
    if i is None:
        return
    lines[i + 1:i + 1] = UNIT_CAPS
    with open(path, "w") as fh:
        fh.write("\n".join(lines))
    subprocess.run(["systemctl", "daemon-reload"])


def music(c, args):
    """music list | music add PATH | music remove PATH - the same list the room computer's u+ and u- change."""
    import types
    import library
    lib = library.Library(types.SimpleNamespace(db=db(c), settings={}), c.dir, c.flag("music_paths"))
    sub = args[0] if args else "list"
    if sub == "add" and len(args) > 1:
        msg, raw, real = lib.check(" ".join(args[1:]))
        if real:
            lib.add(raw, real, "shamstalk-server")
        out(T(msg) if "%" not in msg else msg)
        return
    if sub in ("remove", "rm") and len(args) > 1:
        out(lib.remove(" ".join(args[1:])))
        return
    roots = lib.roots()
    if not c.flag("music_paths"):
        out(T("Playing server folders is off on this server (music_paths = no)"))
    out("%s: %d" % (T("Allowed music folders"), len(roots)))
    for r in roots:
        out("  %s  (%s, %s)" % (r["path"], r["by"], time.strftime("%Y-%m-%d", time.localtime(r["ts"]))))


def uninstall(c):
    need_root()
    if not ask_yes("Remove Shams Talk server from this computer?", False):
        return
    drop = ask_yes("Delete the data too (accounts, rooms, files)? Without it a new install starts empty.", False)
    if LINUX:
        subprocess.run(["systemctl", "disable", "--now", SERVICE], capture_output=True)
        for p in ("/etc/systemd/system/%s.service" % SERVICE, "/usr/local/bin/shamstalk-server"):
            try:
                os.remove(p)
            except OSError:
                pass
        subprocess.run(["systemctl", "daemon-reload"], capture_output=True)
        shutil.rmtree(APP_DIR, ignore_errors=True)
    elif os.name == "nt":
        subprocess.run(["schtasks", "/End", "/TN", "Shams Talk Server"], capture_output=True)
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", "Shams Talk Server"], capture_output=True)
    if drop:
        shutil.rmtree(c.dir, ignore_errors=True)
        out(T("Removed together with the data."))
    else:
        out(T("Removed. The data stays in %s") % c.dir)


# ---------- the command line ----------
def parse(argv):
    a = {"cmd": "", "args": []}
    i = 0
    while i < len(argv):
        x = argv[i]
        if x in ("--wd", "-wd", "--lang", "--name", "--room", "--port", "--admin", "--host") and i + 1 < len(argv):
            a[x.lstrip("-")] = argv[i + 1]
            i += 2
            continue
        if x in ("--yes", "-y"):
            a["yes"] = True
        elif x == "--background":
            a["background"] = True
        elif x in ("-h", "--help"):
            a["cmd"] = "help"
        elif not a["cmd"]:
            a["cmd"] = x
        else:
            a["args"].append(x)
        i += 1
    return a


def main(argv=None):
    a = parse(sys.argv[1:] if argv is None else argv)
    c = srvconf.init(a.get("wd"))
    srvtext.set_lang(a.get("lang") or c.get("lang"))
    cmd = a["cmd"] or "run"
    if cmd == "run":
        import shams_server
        shams_server.run()
    elif cmd == "status":
        status(c)
    elif cmd == "key":
        show_key(c)
        out("%s: %s" % (T("Certificate fingerprint (technical)"), fingerprint(c)))
    elif cmd == "admin-code":
        admin_code(c)
    elif cmd == "setup":
        setup(c, a)
    elif cmd == "tokens":
        tokens(c, a["args"][0] if a["args"] and a["args"][0] in ("yam", "vk") else None)
    elif cmd == "backup":
        backup(c, a["args"][0] if a["args"] else None)
    elif cmd == "restore" and a["args"]:
        restore(c, a["args"][0])
    elif cmd == "log":
        show_log(c, int(a["args"][0]) if a["args"] and a["args"][0].isdigit() else 50)
    elif cmd == "restart":
        restart()
    elif cmd == "update":
        update(c)
    elif cmd == "music":
        music(c, a["args"])
    elif cmd == "uninstall":
        uninstall(c)
    elif cmd in ("help", "?"):
        out(T("HELP"))
    else:
        out(T("Unknown command: %s") % cmd)
        out(T("HELP"))
        sys.exit(2)


if __name__ == "__main__":
    main()
