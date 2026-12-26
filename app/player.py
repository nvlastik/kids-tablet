"""Постоянно запущенный mpv, управление через сокет."""
import json, os, socket, subprocess, threading, time
from pathlib import Path

from net import UA

HERE = Path(__file__).resolve().parent
# Без этого glibc раздаёт память двум десяткам потоков кусками и не возвращает: +6 МБ в минуту при показе подряд.
MALLOC = {"MALLOC_ARENA_MAX": "1", "MALLOC_MMAP_THRESHOLD_": "65536", "MALLOC_TRIM_THRESHOLD_": "131072"}


class Player:
    def __init__(self, on_event, audio_device=None):
        self.on_event = on_event  # вызывается из потока чтения
        self.audio_device = audio_device
        self.path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), f"kids-mpv-{os.getpid()}.sock")
        self.proc = self.sock = None
        self.lock = threading.Lock()
        self.loads = 0

    def start(self):
        args = ["mpv", "--no-config", "--idle=yes", "--force-window=no", "--fs", "--vo=gpu", "--gpu-api=opengl",
                "--hwdec=vaapi", "--ao=alsa", "--osc=no", "--input-default-bindings=no", "--osd-level=0",
                "--volume=45", f"--user-agent={UA}", "--stop-screensaver=no", "--volume-max=100", "--cache=yes", "--cache-secs=90", "--demuxer-max-bytes=32MiB",
                "--demuxer-max-back-bytes=8MiB", "--network-timeout=10", "--ytdl=no", "--no-terminal",
                "--cursor-autohide=always", f"--script={HERE / 'controls.lua'}", f"--input-ipc-server={self.path}"]
        if self.audio_device:
            args.append(f"--audio-device={self.audio_device}")
        if self.sock:
            self.sock.close()
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, env={**os.environ, **MALLOC})
        for _ in range(100):
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(self.path)
                break
            except OSError:
                s.close()
                if self.proc.poll() is not None:
                    raise RuntimeError("mpv не запустился")
                time.sleep(0.1)
        else:
            raise RuntimeError("mpv не отвечает")
        self.sock = s
        threading.Thread(target=self._read, args=(s,), daemon=True).start()
        self.command("observe_property", 1, "time-pos")
        self.command("observe_property", 2, "duration")
        self.command("observe_property", 3, "pause")

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def command(self, *args, request_id=0):
        try:
            with self.lock:
                self.sock.sendall(json.dumps({"command": args, "request_id": request_id}).encode() + b"\n")
        except OSError:
            pass  # mpv упал: придёт player-gone

    def play(self, url, start=0):
        """Возвращает номер загрузки: по нему отличаем события этого ролика от запоздалых чужих."""
        if not self.alive():
            self.start()
        self.command("set_property", "pause", False)
        self.loads += 1
        self.command("loadfile", url, "replace", -1, {"start": str(int(start))}, request_id=self.loads)
        return self.loads

    def set_volume(self, v):
        if self.alive():
            self.command("set_property", "volume", v)

    def stop(self):
        if self.alive():
            self.command("stop")

    def _read(self, sock):
        try:
            for line in sock.makefile("rb"):
                msg = json.loads(line)
                if "event" in msg:
                    self.on_event(msg)
                elif msg.get("request_id"):
                    self.on_event({"event": "loaded", "load": msg["request_id"], "ok": msg.get("error") == "success",
                                   "entry": (msg.get("data") or {}).get("playlist_entry_id")})
        except (OSError, ValueError):
            pass
        self.on_event({"event": "player-gone"})

    def memory(self):
        """Сколько памяти занимает mpv, МБ."""
        try:
            with open(f"/proc/{self.proc.pid}/status") as f:
                return next(int(line.split()[1]) for line in f if line.startswith("VmRSS")) // 1024
        except (OSError, AttributeError, StopIteration, ValueError):
            return 0

    def restart(self):
        self.proc.terminate()
        try:
            self.proc.wait(3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.start()

    def close(self):
        if self.alive():
            self.proc.terminate()
        Path(self.path).unlink(missing_ok=True)
