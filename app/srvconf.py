"""Where the server keeps its data and what shams_server.ini says. Everything else (name, message of the day,
rights, flood) lives in the database and is changed from the program (F9)."""
import configparser
import os
import sys

INI = "shams_server.ini"
GITHUB_REPO = "FarruxJumanazarov/shamstalk-server"  # server packages and their signed update list live in its Releases
RELEASES = "https://github.com/%s/releases" % GITHUB_REPO
FROZEN = getattr(sys, "frozen", False)
DEFAULTS = {
    "port": "10450",
    "udp_port": "0",          # 0: the same as port
    "host": "0.0.0.0",        # the address to listen on
    "public_host": "",        # the address people type (a domain or the outside IP); found by itself when empty
    "min_free_gb": "2",       # free disk space that uploads never take
    "lang": "en",             # the language of this console; the log is always English
    "log_size_mb": "5",
    "directory": "no",        # only the official server keeps the list of open servers
    "music_paths": "yes",     # administrators may allow server folders for the room computer (u+)
    "official_host": "itblind.uz",
    "official_port": "10450",
    "update_url": RELEASES + "/latest/download/server-update.json",
    "update_check": "yes",    # every 6 hours: is there a newer server? Its administrators are told
}


def default_dir():
    if os.environ.get("SHAMS_DATA"):
        return os.environ["SHAMS_DATA"]
    if os.name == "nt":
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ShamsTalkServer")
    if FROZEN or os.path.isdir("/var/lib/shamstalk"):
        return "/var/lib/shamstalk"
    return "/opt/shamstalk/data"  # the official server, run from its sources


class Conf:
    def __init__(self, wd=None):
        self.dir = os.path.abspath(wd or default_dir())
        self.path = os.path.join(self.dir, INI)
        self.cp = configparser.ConfigParser()
        self.cp["server"] = dict(DEFAULTS)
        if self.dir.replace(os.sep, "/").endswith("/opt/shamstalk/data"):
            # the official server, run from its sources: other sites share its disk, and it keeps the open list;
            # playing server folders is on, as on every server
            self.cp["server"].update(min_free_gb="10", directory="yes")
        if os.path.exists(self.path):
            self.cp.read(self.path, encoding="utf-8")
        env = {"port": "SHAMS_PORT", "udp_port": "SHAMS_UDP_PORT", "host": "SHAMS_HOST", "lang": "SHAMS_LANG",
               "directory": "SHAMS_DIRECTORY", "public_host": "SHAMS_PUBLIC_HOST"}
        for k, e in env.items():  # the official server's service file sets these
            if os.environ.get(e):
                self.cp["server"][k] = os.environ[e]
        if os.environ.get("SHAMS_MIN_FREE"):
            self.cp["server"]["min_free_gb"] = str(int(os.environ["SHAMS_MIN_FREE"]) / 1024 ** 3)

    def get(self, k):
        return self.cp["server"].get(k, DEFAULTS.get(k, ""))

    def int(self, k):
        try:
            return int(float(self.get(k)))
        except ValueError:
            return int(DEFAULTS[k])

    def flag(self, k):
        return self.get(k).strip().lower() in ("1", "yes", "true", "on", "y")

    @property
    def port(self):
        return self.int("port")

    @property
    def udp_port(self):
        return self.int("udp_port") or self.port

    @property
    def min_free(self):
        try:
            return int(float(self.get("min_free_gb")) * 1024 ** 3)
        except ValueError:
            return 2 * 1024 ** 3

    def set(self, **kw):
        for k, v in kw.items():
            self.cp["server"][k] = str(v)

    def save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("# Shams Talk server settings. Passwords are never written here.\n"
                     "# Change with: shamstalk-server setup (or edit and run: shamstalk-server restart)\n")
            self.cp.write(fh)
        os.replace(tmp, self.path)


_conf = None


def init(wd=None):
    global _conf
    _conf = Conf(wd)
    os.makedirs(_conf.dir, exist_ok=True)
    os.environ["SHAMS_DATA"] = _conf.dir
    return _conf


def conf():
    return _conf or init()
