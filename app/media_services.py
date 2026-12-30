"""Music sources of the room computer: VK, Yandex Music, any URL (direct stream or a page via yt-dlp)
and the room's own files. The VK and Yandex parts follow TTMediaBot (MIT, Gumerov Amir Eduardovich).
Every function here is blocking: call it from a worker thread."""
import json
import logging
import os
import re
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

log = logging.getLogger("shams.media")

AUDIO_EXT = (".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".flac", ".wav", ".wma", ".mp4", ".mkv", ".webm",
             ".m3u8", ".pls", ".m3u", ".aiff", ".amr", ".mka", ".avi", ".mov")
VK_HOSTS = ("vk.com", "www.vk.com", "m.vk.com", "vkontakte.ru", "www.vkontakte.ru", "m.vkontakte.ru", "vk.ru")
YAM_HOSTS = ("music.yandex.ru", "music.yandex.com", "music.yandex.uz", "music.yandex.kz", "music.yandex.by")
SERVICE_TITLES = {"vk": "VK", "yam": "Yandeks Musiqa", "files": "xona fayllari"}


class NothingFound(Exception):
    pass


class ServiceError(Exception):
    pass


PUBLIC_PORTS = (80, 443, 8000)  # what this server itself offers to everyone (sites, radio)


def own_addresses():
    out = set()
    for fam, probe in ((socket.AF_INET, "8.8.8.8"), (socket.AF_INET6, "2001:4860:4860::8888")):
        try:
            with socket.socket(fam, socket.SOCK_DGRAM) as q:
                q.connect((probe, 53))
                out.add(q.getsockname()[0])
        except OSError:
            pass
    return out


def check_url(url):
    """Only real internet addresses: a link must not reach into the server or its network."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ServiceError("Faqat http yoki https havolasini yozing")
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
        addrs = {a[4][0].split("%")[0] for a in socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)}
    except (OSError, ValueError):
        raise ServiceError("Bu manzil topilmadi")
    own = own_addresses()
    for a in addrs:
        ip = ipaddress.ip_address(a)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if str(ip) in own:
            if port not in PUBLIC_PORTS:
                raise ServiceError("Bu manzilni ochib bo'lmaydi")
        elif not ip.is_global or ip.is_multicast:
            raise ServiceError("Bu manzilni ochib bo'lmaydi")
    return url


def follow(url):
    """The final address after redirects, every step checked."""
    import requests
    for _ in range(6):
        check_url(url)
        try:
            with requests.get(url, stream=True, timeout=10, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0"}) as r:
                to = r.headers.get("Location") if r.is_redirect else None
        except requests.RequestException:
            return url  # some radio servers answer in their own way: FFmpeg will try
        if not to:
            return url
        url = urljoin(url, to)
    raise ServiceError("Bu havola juda ko'p joyga yo'naltiradi")


class Track:
    def __init__(self, title, service, url=None, ref=None, live=False, headers=None, duration=0):
        self.title = title or "Nomsiz"
        self.service = service
        self.url = url
        self.ref = ref  # data to get a fresh link when the track starts (links expire)
        self.live = live
        self.headers = headers or {}
        self.duration = duration

    def to_json(self):
        ref = self.ref
        if self.service == "vk":
            ref = {"q": self.title}  # VK links expire: find the song again by its name
        return {"title": self.title, "service": self.service, "url": self.url if self.service in ("url", "files", "path") else None,
                "ref": ref, "live": self.live}

    @staticmethod
    def from_json(d):
        return Track(d.get("title"), d.get("service"), url=d.get("url"), ref=d.get("ref"), live=d.get("live", False))


ALL_SERVICES = ("vk", "yam", "files")
NO_TOKEN = "Xato: token kiritilmagan"
BAD_TOKEN = "Xato: token noto'g'ri"
NO_PLUS = "Ogohlantirish: Yandeks Plus yo'q"


class Services:
    """VK and Yandex Music work only with the owner's own tokens (services.json); room files, links and radio
    always work. A changed services.json is taken at once: nothing restarts, the music goes on."""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "services.json")
        self.cfg = {}
        self.mtime = None
        self.bad = {}  # service -> why it does not work (a token refused)
        self.warn = {}
        self._vk = None
        self._yam = None
        self.reload(first=True)

    def reload(self, first=False):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            m = 0
        if m == self.mtime:
            return
        self.mtime = m
        try:
            with open(self.path, encoding="utf-8") as fh:
                cfg = json.load(fh)
            self.cfg = cfg if isinstance(cfg, dict) else {}
        except Exception:
            self.cfg = {}
            if first and m:
                log.warning("services.json could not be read: VK and Yandex Music are off")
        if not first:
            log.info("services.json changed: tokens reloaded")
        self._vk = self._yam = None
        self.bad, self.warn = {}, {}

    def token(self, svc):
        return str((self.cfg.get(svc) or {}).get("token") or "").strip()

    def problem(self, svc):
        """Why a service does not work ('' when it works); a warning is not a problem."""
        self.reload()
        if svc == "files":
            return ""
        if not self.token(svc):
            return NO_TOKEN
        return self.bad.get(svc, "")

    def note(self, svc):
        """What the service list says next to the name: an error, a warning or nothing."""
        return self.problem(svc) or self.warn.get(svc, "")

    def available(self):
        """Working services; the first one is the default (never a broken one)."""
        out = [k for k in ALL_SERVICES if not self.problem(k)]
        return out or ["files"]

    # ---------- VK ----------
    def vk(self):
        if self._vk is None:
            import requests
            import vk_api
            http = requests.Session()
            http.headers.update({"User-agent": "VKAndroidApp/6.2-5091 (Android 9; SDK 28; samsungexynos7870; "
                                               "samsung j6lte; 720x1450)"})
            if self.problem("vk"):
                raise ServiceError("%s\nvk o'chirilgan" % self.problem("vk"))
            sess = vk_api.VkApi(token=self.token("vk"), session=http, api_version="5.89")
            api = sess.get_api()
            try:
                api.account.getInfo()
            except Exception as e:
                if "auth" in str(e).lower() or "token" in str(e).lower() or "5]" in str(e):
                    self.bad["vk"] = BAD_TOKEN
                raise ServiceError("VK ga ulanib bo'lmadi: %s" % e)
            self._vk = api
        return self._vk

    @staticmethod
    def _vk_tracks(items):
        out = []
        for a in items:
            if a.get("url"):
                out.append(Track("%s - %s" % (a.get("artist", ""), a.get("title", "")), "vk", url=a["url"],
                                 duration=a.get("duration", 0)))
        return out

    def vk_search(self, q):
        try:
            r = self.vk().audio.search(q=q, count=100, sort=0)
        except ServiceError:
            raise
        except Exception as e:
            self._vk = None
            raise ServiceError("VK qidiruvi ishlamadi: %s" % e)
        tracks = self._vk_tracks(r.get("items", []))
        if not tracks:
            raise NothingFound()
        return tracks

    def vk_get(self, url):
        api = self.vk()
        path = urlparse(url).path[1:]
        if "music/" in path or "playlist" in path:
            ids = re.findall(r"(-?\d+)_(\d+)", path)
            if not ids:
                raise NothingFound()
            o, p = ids[0]
            r = api.audio.get(owner_id=int(o), album_id=int(p))
        elif path.startswith("audio"):
            r = {"items": api.audio.getById(audios=[path[5:]])}
        else:
            info = api.utils.resolveScreenName(screen_name=path)
            if not info:
                raise NothingFound()
            oid = -info["object_id"] if info["type"] == "group" else info["object_id"]
            r = api.audio.get(owner_id=oid, count=6000)
        tracks = self._vk_tracks(r.get("items", []))
        if not tracks:
            raise NothingFound()
        return tracks

    # ---------- Yandex Music ----------
    def yam(self):
        if self._yam is None:
            from yandex_music import Client
            if self.problem("yam"):
                raise ServiceError("%s\nyam o'chirilgan" % self.problem("yam"))
            try:
                self._yam = Client(token=self.token("yam")).init()
            except Exception as e:
                if "unauthorized" in str(e).lower() or "401" in str(e) or "token" in str(e).lower():
                    self.bad["yam"] = BAD_TOKEN
                raise ServiceError("Yandeks Musiqaga ulanib bo'lmadi: %s" % e)
            try:
                if not self._yam.me.plus.has_plus:
                    self.warn["yam"] = NO_PLUS  # songs are only 30 seconds long
            except Exception:
                pass
        return self._yam

    @staticmethod
    def _yam_track(t):
        artists = " & ".join(a.name for a in (t.artists or []) if a.name)
        title = "%s - %s" % (artists, t.title) if artists else t.title
        return Track(title, "yam", ref={"id": str(t.track_id)}, duration=(t.duration_ms or 0) // 1000)

    def yam_search(self, q):
        try:
            r = self.yam().search(text=q, nocorrect=True, type_="track")
        except ServiceError:
            raise
        except Exception as e:
            self._yam = None
            raise ServiceError("Yandeks qidiruvi ishlamadi: %s" % e)
        res = r.tracks.results if r and r.tracks else []
        tracks = [self._yam_track(t) for t in res if getattr(t, "available", True)]
        if not tracks:
            raise NothingFound()
        return tracks

    def yam_get(self, url):
        c = self.yam()
        p = urlparse(url).path.strip("/").split("/")
        if "track" in p:
            tid = p[p.index("track") + 1]
            alb = p[p.index("album") + 1] if "album" in p else None
            ts = c.tracks(["%s:%s" % (tid, alb) if alb else tid])
        elif "album" in p:
            album = c.albums_with_tracks(p[p.index("album") + 1])
            ts = [t for vol in (album.volumes or []) for t in vol]
        elif "artist" in p:
            ts = c.artists_tracks(p[p.index("artist") + 1]).tracks
        elif "users" in p and "playlists" in p:
            pl = c.users_playlists(kind=p[p.index("playlists") + 1], user_id=p[p.index("users") + 1])
            ts = [x.track or x.fetch_track() for x in pl.tracks]
        else:
            raise NothingFound()
        tracks = [self._yam_track(t) for t in ts if t]
        if not tracks:
            raise NothingFound()
        return tracks

    def yam_link(self, tid):
        infos = self.yam().tracks_download_info(tid, get_direct_links=True)
        if not infos:
            raise ServiceError("Bu qo'shiqni yuklab bo'lmaydi")
        best = max(infos, key=lambda i: (i.codec == "mp3", i.bitrate_in_kbps or 0))
        return best.direct_link

    # ---------- any URL ----------
    def url_get(self, url):
        url = url.strip()
        if "://" not in url:
            url = "https://" + url
        check_url(url)
        host = (urlparse(url).hostname or "").lower()
        for svc, hosts in (("vk", VK_HOSTS), ("yam", YAM_HOSTS)):
            if host in hosts and self.problem(svc):
                raise ServiceError("Havolani ochib bo'lmadi: %s o'chirilgan" % svc)
        if host in VK_HOSTS:
            return self.vk_get(url)
        if host in YAM_HOSTS:
            return self.yam_get(url)
        path = urlparse(url).path.lower()
        if path.endswith(AUDIO_EXT) or not path.strip("/"):
            # a file or a radio stream: FFmpeg opens it directly
            live = not path.strip("/") or path.endswith((".m3u8", ".m3u", ".pls"))
            return [Track(os.path.basename(path) or host, "url", url=url, live=live)]
        try:
            import yt_dlp
            follow(url)
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
                                   "skip_download": True}) as y:
                info = y.extract_info(url, download=False)
        except ServiceError:
            raise
        except Exception:
            # maybe still a plain stream without an extension
            return [Track(host, "url", url=url, live=True)]
        if info.get("_type") == "playlist":
            tracks = [Track(e.get("title"), "page", ref={"url": e.get("url") or e.get("webpage_url")})
                      for e in info.get("entries") or [] if e.get("url") or e.get("webpage_url")]
            if not tracks:
                raise NothingFound()
            return tracks
        return [Track(info.get("title"), "page", ref={"url": info.get("webpage_url") or url},
                      live=bool(info.get("is_live")), duration=info.get("duration") or 0)]

    def page_link(self, url):
        import yt_dlp
        check_url(url)
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "format": "bestaudio/best",
                               "noplaylist": True}) as y:
            info = y.extract_info(url, download=False)
        return check_url(info["url"]), info.get("http_headers") or {}

    # ---------- common ----------
    def check_token(self, svc, token):
        """For the setup questions: 'ok', 'bad' or 'noplus' (Yandex without Plus); never logged."""
        if svc == "yam":
            from yandex_music import Client
            try:
                c = Client(token=token).init()
            except Exception:
                return "bad"
            try:
                return "ok" if c.me.plus.has_plus else "noplus"
            except Exception:
                return "ok"
        import vk_api
        try:
            vk_api.VkApi(token=token, api_version="5.89").get_api().account.getInfo()
            return "ok"
        except Exception:
            return "bad"

    def search(self, service, q, files=None):
        if service != "files" and self.problem(service):
            raise ServiceError("Tanlangan xizmat hozir ishlamayapti")
        if service == "vk":
            return self.vk_search(q)
        if service == "yam":
            return self.yam_search(q)
        words = (q or "").lower().split()
        tracks = [Track(os.path.splitext(f["name"])[0], "files", url=f["path"]) for f in sorted(files or [], key=lambda f: f["name"].lower())
                  if all(w in f["name"].lower() for w in words)
                  and os.path.splitext(f["name"])[1].lower() in AUDIO_EXT]
        if not tracks:
            raise NothingFound()
        return tracks

    path_guard = None  # set by the server: may this server folder still be played?

    def resolve(self, t):
        """Fresh playable (url, headers) for a track."""
        if t.service == "path":
            if not self.path_guard or not self.path_guard(t.url):
                raise ServiceError("Bunday fayl yoki papka yo'q")
            return t.url, {}
        if t.service == "yam":
            return self.yam_link(t.ref["id"]), {}
        if t.service == "page":
            return self.page_link(t.ref["url"])
        if t.service == "vk" and not t.url and t.ref and t.ref.get("q"):
            return self.vk_search(t.ref["q"])[0].url, {}
        if t.service == "url":
            return follow(t.url), t.headers
        return t.url, t.headers
