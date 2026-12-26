"""Карта тачскрина и коды кнопок: закрасить клетки, нажать громкость и Win. Читает evdev напрямую."""
import glob, os, select, struct, sys, time
sys.path.insert(0, os.path.expanduser("~/kids/vendor"))
import pygame
W, H, CX, CY = 1280, 800, 8, 5
FMT = "llHHi"; SZ = struct.calcsize(FMT)
fds = {}
for p in glob.glob("/dev/input/event*"):
    name = open(f"/sys/class/input/{os.path.basename(p)}/device/name").read().strip()
    try: fds[os.open(p, os.O_RDONLY | os.O_NONBLOCK)] = name
    except OSError as e: print("нет доступа", p, name, e)
pygame.display.init(); pygame.font.init()
s = pygame.display.set_mode((W, H), pygame.FULLSCREEN); pygame.mouse.set_visible(False)
f = pygame.font.Font(pygame.font.match_font("dejavusans", bold=True), 30)
cells, keys, raw, sdl, x, y = {}, {}, [], [], None, None
end = time.time() + float(sys.argv[1]); dirty = True
while time.time() < end and not (len(cells) == CX * CY):
    for fd in select.select(list(fds), [], [], .03)[0]:
        try: buf = os.read(fd, SZ * 64)
        except OSError: continue
        for i in range(0, len(buf) - SZ + 1, SZ):
            _, _, t, c, v = struct.unpack_from(FMT, buf, i)
            if "TouchController" in fds[fd]:
                if t == 3 and c == 0: x = v
                if t == 3 and c == 1: y = v
                if t == 0 and x is not None and y is not None:
                    raw.append((x, y)); k = (min(CX - 1, x * CX // 32768), min(CY - 1, y * CY // 32768))
                    cells[k] = cells.get(k, 0) + 1; dirty = True
            elif t == 1 and v == 1:
                keys[(fds[fd], c)] = keys.get((fds[fd], c), 0) + 1; dirty = True
    for e in pygame.event.get():
        if e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION): sdl.append(e.pos)
    if dirty:
        dirty = False; s.fill((255, 246, 224))
        for a in range(CX):
            for b in range(CY):
                pygame.draw.rect(s, (90, 180, 90) if (a, b) in cells else (225, 215, 190), (a * 160 + 4, b * 160 + 4, 152, 152), border_radius=16)
        for n, l in enumerate(["Закрась пальцем все клетки", "Веди медленно, особенно сверху", f"{len(cells)} из {CX * CY}"]):
            t = f.render(l, True, (52, 48, 84)); s.blit(t, t.get_rect(center=(W // 2, 340 + n * 60)))
        pygame.display.flip()
print("клеток", len(cells), "из", CX * CY)
for b in range(CY): print(" ".join(f"{cells.get((a, b), 0):4d}" for a in range(CX)))
if raw: print("raw x", min(r[0] for r in raw), max(r[0] for r in raw), "y", min(r[1] for r in raw), max(r[1] for r in raw), "точек", len(raw))
if sdl: print("SDL x", min(p[0] for p in sdl), max(p[0] for p in sdl), "y", min(p[1] for p in sdl), max(p[1] for p in sdl), "точек", len(sdl))
print("кнопки", keys)
