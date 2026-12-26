"""Общее: сеть, пути, атомарная запись."""
import http.cookiejar, os, ssl, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = Path(os.environ.get("KIDS_BASE", HERE))  # версия из образа: там же vendor и обложки
DATA = Path(os.environ.get("KIDS_DATA", Path.home() / ".local/share/kids-tablet"))
CACHE = DATA / "cache"
# Видеосерверы VK сверяют User-Agent страницы и плеера, поэтому он один на всех.
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
MAX_BYTES = 20 * 1024 * 1024

# Один контекст на всё: загрузка сертификатов на C-50 заметно дорогая.
_TLS = urllib.request.HTTPSHandler(context=ssl.create_default_context())
OPENER = urllib.request.build_opener(_TLS)
VK_OPENER = urllib.request.build_opener(_TLS, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def fetch(url, timeout=12, data=None, headers=None, opener=None, limit=MAX_BYTES):
    req = urllib.request.Request(url, data, {"User-Agent": UA, **(headers or {})})
    with (opener or OPENER).open(req, timeout=timeout) as r:
        body = r.read(limit + 1)
        if len(body) > limit:
            raise OSError("слишком большой ответ")
        return body


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}-{time.monotonic_ns()}")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


SPARE = Path("/tmp/kids-cache")


def write_cache(path, data):
    """Кэш не обязателен: если раздел данных заполнен или стал только для чтения, работаем через память."""
    try:
        write_atomic(path, data)
        return path
    except OSError:
        spare = SPARE / path.name
        write_atomic(spare, data)
        return spare
