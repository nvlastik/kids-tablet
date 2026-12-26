"""Откуда берутся мультики: Rutube, VK Видео и флешка. Без браузера, входа и ключей.

Видео - словарь {id, title, duration, thumb}; id начинается с rt:, vk: или usb:.
"""
import hashlib, html, json, os, re, subprocess, threading, time, urllib.parse
from pathlib import Path

import net
from net import CACHE, write_cache

KIDS_CATEGORIES = {7, 42}  # Rutube: «Мультфильмы», «Детям»
SEARCH_TTL = 6 * 3600
FIELDS = ("id", "title", "duration", "thumbnail_url", "author", "category", "pg_rating", "is_official", "is_adult",
          "is_paid", "is_hidden", "is_deleted", "is_locked", "is_audio", "is_livestream")
VIDEO_EXT = {".mp4", ".mkv", ".avi", ".m4v", ".mov", ".webm", ".mpg", ".mpeg", ".ts", ".wmv", ".flv"}
USB_ROOT = Path(os.environ.get("KIDS_USB", "/run/kids-usb"))


# --- Rutube ---
def rt_query(query):
    url = "https://rutube.ru/api/search/video/?" + urllib.parse.urlencode({"query": query, "format": "json"})
    return [{k: v.get(k) for k in FIELDS} for v in json.loads(net.fetch(url))["results"]]


def rt_safe(v, max_age, trusted=(), blocked=()):
    """Нет отметки возраста или она выше разрешённой - не показываем."""
    author = (v.get("author") or {}).get("id")
    age = (v.get("pg_rating") or {}).get("age")
    if age is None or age > max_age or author in blocked:
        return False
    if any(v.get(k) for k in ("is_adult", "is_paid", "is_hidden", "is_deleted", "is_locked", "is_audio", "is_livestream")):
        return False
    if not v.get("title") or not v.get("thumbnail_url") or (v.get("duration") or 0) < 60:
        return False
    return author in trusted or (v.get("category") or {}).get("id") in KIDS_CATEGORIES


def rt_slim(v):
    return {"id": "rt:" + v["id"], "title": v["title"], "duration": v["duration"], "thumb": v["thumbnail_url"]}


def rt_streams(vid, max_height):
    """Адреса от лучшего подходящего качества к худшему, с запасными серверами."""
    opts = json.loads(net.fetch(f"https://rutube.ru/api/play/options/{vid}/?format=json"))
    master = opts["video_balancer"]["m3u8"]
    return pick_variants(net.fetch(master).decode(), master, max_height)


def pick_variants(text, base, max_height):
    found, height = [], None
    for line in text.splitlines():
        if line.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r"RESOLUTION=\d+x(\d+)", line)
            height = int(m[1]) if m else 0
        elif line and not line.startswith("#") and height is not None:
            found.append((height, urllib.parse.urljoin(base, line)))
            height = None
    fit = [f for f in found if f[0] <= max_height]
    if fit:
        return [u for _, u in sorted(fit, key=lambda f: -f[0])]
    return [u for _, u in sorted(found, key=lambda f: f[0])] or [base]


# --- VK Видео ---
def vk_call(**data):
    page = "https://vk.com/al_video.php"
    body = net.fetch(page, data=urllib.parse.urlencode({**data, "al": 1}).encode(), opener=net.VK_OPENER,
                     headers={"X-Requested-With": "XMLHttpRequest", "Referer": page})
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        text = body.decode("cp1251", "replace")
    code, payload = json.loads(text)["payload"]
    if str(code) != "0":
        raise ValueError(f"VK ответил кодом {code}")
    return payload


def seconds(clock):
    total = 0
    for part in str(clock).split(":"):
        if not part.isdigit():
            return 0
        total = total * 60 + int(part)
    return total


def vk_query(query):
    payload = vk_call(act="search_video", q=query, offset=0)
    rows = next(x["list"] for x in payload if isinstance(x, dict) and "list" in x)
    return [{"owner": r[0], "id": f"{r[0]}_{r[1]}", "thumb": r[2], "title": html.unescape(r[3]), "duration": seconds(r[5])}
            for r in rows if len(r) > 5 and isinstance(r[3], str) and isinstance(r[2], str)]


def vk_slim(v):
    return {"id": "vk:" + v["id"], "title": v["title"], "duration": v["duration"], "thumb": v["thumb"]}


def vk_streams(vid, max_height):
    params = vk_call(act="show", video=vid)[-1]["player"]["params"][0]
    by_height = {int(k[3:]): u for k, u in params.items() if re.fullmatch(r"url\d+", k) and u}
    fit = sorted((h for h in by_height if h <= max_height), reverse=True) or sorted(by_height)[:1]
    urls = [by_height[h] for h in fit] + [params[k] for k in ("hls",) if params.get(k)]
    if not urls:
        raise ValueError("VK не дал адрес видео")
    return urls


# --- всё вместе ---
def unique(videos):
    """Повтор в списке зациклил бы показ серий подряд."""
    seen = set()
    return [v for v in videos if not (v["id"] in seen or seen.add(v["id"]))]


class Library:
    def __init__(self, config):
        self.max_age = config["max_age"]
        self.max_height = config["max_height"]
        self.blocked = set(config["blocked_channels"])
        self.rt_trusted = {c for h in config["heroes"] for c in h.get("rutube", [])}
        self.vk_trusted = {c for h in config["heroes"] for c in h.get("vk", [])}
        self.refreshing, self.lock = set(), threading.Lock()

    def _cached(self, source, query):
        """Сохранённый список отдаём сразу, устаревший обновляем в фоне."""
        name = f"{source}-{hashlib.sha1(query.lower().encode()).hexdigest()}.json"
        path = CACHE / "search" / name
        try:
            rows = json.loads(path.read_bytes())
            age = time.time() - path.stat().st_mtime
        except (OSError, ValueError):
            return self._refresh(source, query, path)
        if not 0 <= age < SEARCH_TTL:
            with self.lock:
                if path in self.refreshing:
                    return rows
                self.refreshing.add(path)

            def quietly():
                try:
                    self._refresh(source, query, path)
                except Exception:
                    pass  # нет сети: остаётся старый список
                finally:
                    with self.lock:
                        self.refreshing.discard(path)
            threading.Thread(target=quietly, daemon=True).start()
        return rows

    @staticmethod
    def _refresh(source, query, path):
        rows = {"rt": rt_query, "vk": vk_query}[source](query)
        if rows:  # пустой ответ не затирает рабочий список
            try:
                write_cache(path, json.dumps(rows).encode())
            except OSError:
                pass
        return rows

    def _hero_rt(self, h):
        ch = set(h["rutube"])
        return [rt_slim(v) for v in self._cached("rt", h["query"])
                if (v.get("author") or {}).get("id") in ch and rt_safe(v, 0, ch, self.blocked)]

    def _hero_vk(self, h):
        word = h.get("title_has", "").lower()
        return [vk_slim(v) for v in self._cached("vk", h["query"])
                if v["owner"] in h["vk"] and v["owner"] not in self.blocked and v["duration"] >= 60
                and word in v["title"].lower()]

    def hero(self, h):
        """Только проверенные каналы. Второй источник нужен, если первый сломался или пуст."""
        error = None
        for key, load in (("rutube", self._hero_rt), ("vk", self._hero_vk)):
            if not h.get(key):
                continue
            try:
                videos = load(h)
            except Exception as e:
                error = e
                continue
            if videos:
                return unique(videos)
        if error:
            raise error
        return []

    def search(self, query):
        found, errors = [], []
        try:
            found += [(v["title"], v["author"]["id"] in self.rt_trusted, bool(v.get("is_official")), rt_slim(v))
                      for v in self._cached("rt", query) if rt_safe(v, self.max_age, self.rt_trusted, self.blocked)]
        except Exception as e:
            errors.append(e)
        try:  # у VK нет отметки возраста, поэтому только проверенные каналы
            found += [(v["title"], True, True, vk_slim(v)) for v in self._cached("vk", query)
                      if v["owner"] in self.vk_trusted and v["owner"] not in self.blocked and v["duration"] >= 60]
        except Exception as e:
            errors.append(e)
        if len(errors) == 2:
            raise errors[0]
        words = query.lower().replace("ё", "е").split()

        def rank(f):
            title = f[0].lower().replace("ё", "е")
            return sum(w not in title for w in words), not f[1], not f[2]
        seen, out = set(), []
        for title, _, _, video in sorted(found, key=rank):
            key = (re.sub(r"\W+", "", title.lower()), round(video["duration"] / 5))
            if key not in seen:  # одна серия с двух сайтов
                seen.add(key)
                out.append(video)
        return out

    def streams(self, video_id):
        kind, _, rest = video_id.partition(":")
        if kind == "usb":
            if not Path(rest).is_file():
                raise OSError("флешку вынули")
            return [rest]
        return {"rt": rt_streams, "vk": vk_streams}[kind](rest, self.max_height)


# --- флешка ---
def natural(s):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", s.lower()) if p]


def usb_scan(root=None, limit=1000):
    """Папки с видео: [(название, [видео])]."""
    root = root or USB_ROOT
    folders, count = {}, 0
    for base, dirs, files in os.walk(root, followlinks=False):
        depth = len(Path(base).relative_to(root).parts)
        dirs[:] = sorted((d for d in dirs if d[0] not in ".$" and d != "System Volume Information"), key=natural) if depth < 6 else []
        for f in sorted(files, key=natural):
            p = Path(base, f)
            if f[0] == "." or p.suffix.lower() not in VIDEO_EXT or count >= limit:
                continue
            count += 1
            title = re.sub(r"[_.]+", " ", p.stem).strip() or p.stem
            folders.setdefault(base, []).append({"id": f"usb:{p}", "title": title, "duration": 0, "thumb": f"usb:{p}"})
    return [("Флешка" if len(Path(b).relative_to(root).parts) == 1 else Path(b).name, v) for b, v in folders.items()]


def usb_signature(root=None):
    root = root or USB_ROOT
    try:
        return tuple(sorted(e.name for e in os.scandir(root) if e.is_dir() and os.path.ismount(e.path)))
    except OSError:
        return ()


# --- картинки ---
def thumb_key(url):
    """Подпись и срок в ссылке VK меняются, картинка та же; но id бывает и в параметрах."""
    u = urllib.parse.urlsplit(url)
    same = sorted((k, v) for k, v in urllib.parse.parse_qsl(u.query) if k in ("id", "idx", "i", "type"))
    return u.path + str(same)


def thumb_file(url):
    if url.startswith("usb:"):
        return usb_thumb(Path(url[4:]))
    path = CACHE / "thumbs" / (hashlib.sha1(thumb_key(url).encode()).hexdigest() + ".jpg")
    if not path.exists():
        spare = net.SPARE / path.name
        if spare.exists():
            return spare
        return write_cache(path, net.fetch(url + "?width=400" if "rtbcdn.ru" in url and "?" not in url else url, limit=3 << 20))
    return path


def usb_thumb(src):
    st = src.stat()
    path = CACHE / "thumbs" / (hashlib.sha1(f"{src.name}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest() + ".jpg")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.stem}-{time.monotonic_ns()}.jpg")
        try:
            for at in ("60", "3", "0"):
                subprocess.run(["nice", "-n", "15", "ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", at, "-i", f"file:{src}",
                                "-frames:v", "1", "-vf", "scale=400:-2", str(tmp)], timeout=25, check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if tmp.exists() and tmp.stat().st_size:
                    tmp.replace(path)
                    break
            else:
                raise OSError("нет кадра")
        finally:
            tmp.unlink(missing_ok=True)
    return path


def prune(keep_thumbs=1500, keep_lists=200):
    for sub, keep in (("thumbs", keep_thumbs), ("search", keep_lists)):
        files = []
        for p in (CACHE / sub).glob("*"):
            try:
                files.append((p.stat().st_mtime, p))
            except OSError:
                pass
        for _, p in sorted(files, reverse=True, key=lambda f: f[0])[keep:]:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                return
    spare = sorted(net.SPARE.glob("*"), key=lambda p: p.stat().st_mtime) if net.SPARE.exists() else []
    for p in spare[:-300]:
        p.unlink(missing_ok=True)
