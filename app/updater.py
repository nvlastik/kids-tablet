"""Обновления из публичного репозитория. Ставится только то, что подписано ключом владельца.

manifest.json {"version": 7, "sha256": "..."} + manifest.json.sig (ssh-keygen -Y sign) + kids-7.tar.gz.
Новая версия распаковывается рядом и включается при следующем запуске; неудачную откатывает session.sh.
"""
import hashlib, io, json, shutil, subprocess, tarfile

import net
from net import BASE, DATA, HERE

APPS = DATA / "app"
NAMESPACE = "kids-update"
LIMIT = 15 << 20


def version():
    return int((HERE / "VERSION").read_text().strip())


def verify(manifest, signature, signers=None):
    sig = DATA / "manifest.sig"
    net.write_atomic(sig, signature)
    r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(signers or BASE / "allowed_signers"), "-I", "owner",
                        "-n", NAMESPACE, "-s", str(sig)], input=manifest, capture_output=True, timeout=20)
    if r.returncode:
        raise ValueError("подпись обновления не подходит")


def check(url):
    """Возвращает номер установленной новой версии или None."""
    if not url:
        return None
    manifest = net.fetch(url + "/manifest.json", limit=10000)
    info = json.loads(manifest)
    new = info["version"]
    if type(new) is not int or new <= version() or (APPS / f"{new}.bad").exists() or (APPS / str(new) / "kids.py").exists():
        return None
    verify(manifest, net.fetch(url + "/manifest.json.sig", limit=10000))
    blob = net.fetch(f"{url}/kids-{new}.tar.gz", timeout=60, limit=LIMIT)
    if hashlib.sha256(blob).hexdigest() != info["sha256"]:
        raise ValueError("архив обновления повреждён")
    install(blob, new)
    return new


def install(blob, new):
    APPS.mkdir(parents=True, exist_ok=True)
    tmp = APPS / f".{new}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as t:
            t.extractall(tmp, filter="data")
        if int((tmp / "VERSION").read_text()) != new:
            raise ValueError("номер версии в архиве другой")
        subprocess.run(["python3", "-m", "compileall", "-q", str(tmp)], check=True, timeout=120)
        subprocess.run(["sync"], timeout=60)
        tmp.replace(APPS / str(new))
        subprocess.run(["sync"], timeout=60)
        net.write_atomic(APPS / "current", str(new).encode())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for old in APPS.iterdir():  # оставляем новую и ту, что работает сейчас
        if old.is_dir() and old.name.isdigit() and int(old.name) not in (new, version()):
            shutil.rmtree(old, ignore_errors=True)


def mark_good():
    (APPS / f"{version()}.tries").unlink(missing_ok=True)
