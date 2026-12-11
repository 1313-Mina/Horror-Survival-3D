"""
E C H O
=======
You are a blind bat in a lightless cave. Sound is your only sight.

  * SPACE sends out an echo: a sonar ring that briefly reveals the cave walls.
  * Every echo is also heard by the HOLLOWS sleeping in the dark.
    They wake and drift toward wherever you last called out.
  * Gather every glowing moth, then escape through the exit that opens.

Seeing helps you survive, and it also gets you hunted. Use as few echoes as you can.

Controls:  WASD / Arrows = fly    SPACE = echo    ESC / P = pause menu
Menus:     Arrows or mouse to choose, ENTER or click to confirm
Requires:  pip install pygame PyOpenGL
"""
import math
import random
import sys
from array import array
from collections import deque

import pygame
from pygame.locals import (DOUBLEBUF, OPENGL, QUIT, KEYDOWN, MOUSEMOTION, MOUSEBUTTONDOWN,
                           K_ESCAPE, K_SPACE, K_RETURN, K_r, K_p,
                           K_UP, K_DOWN, K_LEFT, K_RIGHT, K_w, K_a, K_s, K_d)
from OpenGL.GL import *

# ----------------------------------------------------------------------------- tuning
WIN_W, WIN_H = 1280, 720
VIEW_W = 22.0                       # world tiles visible horizontally
VIEW_H = VIEW_W * WIN_H / WIN_W

PLAYER_SPEED = 4.2
PLAYER_R = 0.27
PULSE_SPEED = 13.0
PULSE_MAX = 9.0
PULSE_COOLDOWN = 0.55
LIT_FADE = 1.0                      # exponential fade rate of revealed tiles
MEMORY = 0.07                       # faint "remembered" outline of seen walls

HUNT_SPEED = 2.4
CHASE_SPEED = 3.35                  # slower than the player: escape is always possible
HEAR_CLOSE = 2.3                    # hollows sense you this close even without echoes
KILL_DIST = 0.55

LEVEL_COUNT = 12                    # depths shown in level select (you can keep descending past it)


def level_seed(n):
    """Each depth is always the same cave, so choosing a level means something."""
    return 7919 * n + 1337


# ----------------------------------------------------------------------------- helpers
def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def make_maze(w, h, loops):
    """Recursive-backtracker maze, then knock out extra walls so it has loops to escape through."""
    g = [[1] * w for _ in range(h)]
    g[1][1] = 0
    stack = [(1, 1)]
    while stack:
        x, y = stack[-1]
        nbrs = [(dx, dy) for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
                if 0 < x + dx < w - 1 and 0 < y + dy < h - 1 and g[y + dy][x + dx] == 1]
        if nbrs:
            dx, dy = random.choice(nbrs)
            g[y + dy // 2][x + dx // 2] = 0
            g[y + dy][x + dx] = 0
            stack.append((x + dx, y + dy))
        else:
            stack.pop()
    for _ in range(loops):
        x, y = random.randrange(1, w - 1), random.randrange(1, h - 1)
        if g[y][x] == 1:
            horiz = g[y][x - 1] == 0 and g[y][x + 1] == 0 and g[y - 1][x] == 1 and g[y + 1][x] == 1
            vert = g[y - 1][x] == 0 and g[y + 1][x] == 0 and g[y][x - 1] == 1 and g[y][x + 1] == 1
            if horiz or vert:
                g[y][x] = 0
    return g


def neighbours(x, y):
    return ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))


def bfs_dist(grid, start):
    dist = {start: 0}
    q = deque([start])
    while q:
        c = q.popleft()
        for n in neighbours(*c):
            if n not in dist and grid[n[1]][n[0]] == 0:
                dist[n] = dist[c] + 1
                q.append(n)
    return dist


def find_path(grid, start, goal):
    if start == goal:
        return []
    prev = {start: None}
    q = deque([start])
    while q:
        c = q.popleft()
        if c == goal:
            break
        for n in neighbours(*c):
            if n not in prev and grid[n[1]][n[0]] == 0:
                prev[n] = c
                q.append(n)
    if goal not in prev:
        return []
    path, c = [], goal
    while c != start:
        path.append(c)
        c = prev[c]
    path.reverse()
    return path


# ----------------------------------------------------------------------------- audio (synthesised, no files)
class Audio:
    def __init__(self):
        self.ok = False
        try:
            pygame.mixer.pre_init(22050, -16, 1, 512)
            pygame.mixer.init()
            self.sr, _, self.ch = pygame.mixer.get_init()
            self.ok = True
        except Exception:
            return
        self.chirp = self._make([(0.0, 1900, 3400, 0.08, 0.35), (0.17, 1900, 3400, 0.08, 0.10),
                                 (0.31, 1900, 3400, 0.08, 0.04)])
        self.pickup = self._make([(0.0, 880, 1320, 0.18, 0.25), (0.07, 1320, 1760, 0.22, 0.18)])
        self.wake = self._make([(0.0, 110, 55, 0.7, 0.45)], noise=0.35)
        self.death = self._make([(0.0, 220, 35, 1.2, 0.55)], noise=0.5)
        self.open = self._make([(0.0, 523, 523, 0.9, 0.15), (0.12, 659, 659, 0.8, 0.15),
                                (0.24, 784, 784, 0.7, 0.15), (0.36, 1046, 1046, 0.6, 0.15)])

    def _make(self, tones, noise=0.0):
        """tones: (start, f0, f1, duration, volume). Sum of decaying sine sweeps."""
        total = max(s + d for s, _, _, d, _ in tones)
        n = int(self.sr * total) + 1
        buf = [0.0] * n
        for start, f0, f1, dur, vol in tones:
            i0, cnt, phase = int(start * self.sr), int(dur * self.sr), 0.0
            for i in range(cnt):
                t = i / cnt
                phase += 2 * math.pi * (f0 + (f1 - f0) * t) / self.sr
                env = min(1.0, i / 80) * (1 - t) ** 2
                s = math.sin(phase)
                if noise:
                    s = s * (1 - noise) + (random.random() * 2 - 1) * noise
                buf[i0 + i] += s * env * vol
        out = array('h')
        for v in buf:
            s = int(clamp(v, -1, 1) * 32767)
            for _ in range(self.ch):
                out.append(s)
        return pygame.mixer.Sound(buffer=out.tobytes())

    def play(self, name, vol=1.0):
        if self.ok:
            snd = getattr(self, name)
            snd.set_volume(clamp(vol, 0, 1))
            snd.play()


# ----------------------------------------------------------------------------- entities
class Pulse:
    def __init__(self, x, y, max_r, loud=True, speed=PULSE_SPEED):
        self.x, self.y, self.max_r, self.loud, self.speed = x, y, max_r, loud, speed
        self.r = self.prev = 0.0


class Hollow:
    def __init__(self, tx, ty):
        self.x, self.y = tx + 0.5, ty + 0.5
        self.state = 'sleep'          # sleep -> hunt -> linger -> sleep   (chase when close)
        self.path = []
        self.timer = 0.0
        self.glimpse = 0.0
        self.repath = 0.0
        self.phase = random.random() * 10

    @property
    def tile(self):
        return int(self.x), int(self.y)

    def follow(self, speed, dt):
        while self.path and dt > 0:
            gx, gy = self.path[0][0] + 0.5, self.path[0][1] + 0.5
            dx, dy = gx - self.x, gy - self.y
            d = math.hypot(dx, dy)
            step = speed * dt
            if d <= step:
                self.x, self.y = gx, gy
                self.path.pop(0)
                dt -= d / speed
            else:
                self.x += dx / d * step
                self.y += dy / d * step
                dt = 0


# ----------------------------------------------------------------------------- drawing primitives
def glow(x, y, rad, col, a, seg=22):
    glBegin(GL_TRIANGLE_FAN)
    glColor4f(col[0], col[1], col[2], a)
    glVertex2f(x, y)
    glColor4f(col[0], col[1], col[2], 0)
    for i in range(seg + 1):
        t = i / seg * math.tau
        glVertex2f(x + math.cos(t) * rad, y + math.sin(t) * rad)
    glEnd()


def ring(x, y, r, col, a, seg=64):
    glColor4f(col[0], col[1], col[2], a)
    glBegin(GL_LINE_LOOP)
    for i in range(seg):
        t = i / seg * math.tau
        glVertex2f(x + math.cos(t) * r, y + math.sin(t) * r)
    glEnd()


def additive():
    glBlendFunc(GL_SRC_ALPHA, GL_ONE)


def normal_blend():
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)


# ----------------------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.audio = Audio()
        self.fonts = {}
        self.text_cache = {}
        self.state = 'title'
        self.level = 1
        self.time = 0.0
        self.title_rings = []
        self.best = {}
        # menu state
        self.sel = 0                    # highlighted item in title / pause menu
        self.level_sel = 0              # highlighted box in level select
        self.levels_back = 'title'      # where ESC returns to from level select
        self.paused_from = 'play'       # where RESUME returns to
        self.hit = []                   # clickable rects from the last rendered menu: ((x, y, w, h), index)

    # ---------------------------------------------------------------- level setup
    def start_level(self, n):
        self.level = n
        self.new_level()
        self.state = 'play'
        self.hit = []

    def new_level(self):
        random.seed(level_seed(self.level))
        L = min(self.level, 8)
        w, h = 19 + 4 * L, 13 + 2 * L
        self.w, self.h = w, h
        self.grid = make_maze(w, h, (w * h) // 14)
        self.lit = [[0.0] * w for _ in range(h)]
        self.seen = [[0.0] * w for _ in range(h)]
        self.px, self.py, self.face, self.flap = 1.5, 1.5, 0.0, 0.0
        self.cam_x, self.cam_y = self.px, self.py
        self.pulses, self.particles = [], []
        self.cooldown = 0.0
        self.echoes = 0
        self.level_time = 0.0
        self.hint = 7.0
        self.exit_open = False

        dist = bfs_dist(self.grid, (1, 1))
        self.exit = max(dist, key=dist.get)
        floor = list(dist)
        n_moths = 2 + L
        dead_ends = [t for t in floor if dist[t] >= 8 and t != self.exit and self.wall_count(t) == 3]
        random.shuffle(dead_ends)
        tiles = dead_ends[:n_moths]
        if len(tiles) < n_moths:
            extra = [t for t in floor if dist[t] >= 6 and t not in tiles and t != self.exit]
            random.shuffle(extra)
            tiles += extra[:n_moths - len(tiles)]
        self.moths = [[tx + 0.5, ty + 0.5, random.random() * 10] for tx, ty in tiles]
        self.total_moths = len(self.moths)

        cands = [t for t in floor if dist[t] >= 12 and t != self.exit]
        random.shuffle(cands)
        chosen = []
        for c in cands:
            if len(chosen) >= min(1 + L, 10):
                break
            if all(abs(c[0] - o[0]) + abs(c[1] - o[1]) >= 6 for o in chosen):
                chosen.append(c)
        self.hollows = [Hollow(*c) for c in chosen]
        random.seed()

    def wall_count(self, t):
        return sum(self.grid[y][x] for x, y in neighbours(*t))

    def is_wall(self, tx, ty):
        if 0 <= tx < self.w and 0 <= ty < self.h:
            return self.grid[ty][tx] == 1
        return True

    def collides(self, x, y, r):
        for ty in range(int(y - r), int(y + r) + 1):
            for tx in range(int(x - r), int(x + r) + 1):
                if self.is_wall(tx, ty):
                    cx, cy = clamp(x, tx, tx + 1), clamp(y, ty, ty + 1)
                    if (x - cx) ** 2 + (y - cy) ** 2 < r * r:
                        return True
        return False

    def los(self, x0, y0, x1, y1, target=None):
        d = math.hypot(x1 - x0, y1 - y0)
        steps = int(d / 0.2) + 1
        for i in range(1, steps + 1):
            t = i / steps
            tile = (int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t))
            if tile == target:
                return True
            if self.is_wall(*tile):
                return False
        return True

    # ---------------------------------------------------------------- update
    def update(self, dt, keys):
        self.time += dt
        if self.state in ('title', 'levels', 'pause'):      # world is frozen while in menus
            if random.random() < dt * 1.6:
                self.title_rings.append([random.uniform(0, WIN_W), random.uniform(0, WIN_H), 0.0])
            for r in self.title_rings:
                r[2] += dt * 260
            self.title_rings = [r for r in self.title_rings if r[2] < 420]
            return
        if self.state in ('dead', 'clear'):
            self.update_world(dt, None)
            return
        self.level_time += dt
        self.hint = max(0.0, self.hint - dt)
        self.update_world(dt, keys)

    def update_world(self, dt, keys):
        # --- player movement
        moving = False
        if keys is not None:
            vx = (keys[pygame.K_d] or keys[pygame.K_RIGHT]) - (keys[pygame.K_a] or keys[pygame.K_LEFT])
            vy = (keys[pygame.K_s] or keys[pygame.K_DOWN]) - (keys[pygame.K_w] or keys[pygame.K_UP])
            if vx or vy:
                moving = True
                n = math.hypot(vx, vy)
                vx, vy = vx / n * PLAYER_SPEED, vy / n * PLAYER_SPEED
                nx = self.px + vx * dt
                if not self.collides(nx, self.py, PLAYER_R):
                    self.px = nx
                ny = self.py + vy * dt
                if not self.collides(self.px, ny, PLAYER_R):
                    self.py = ny
                target = math.atan2(vy, vx)
                diff = (target - self.face + math.pi) % math.tau - math.pi
                self.face += diff * min(1, dt * 14)
        self.flap += dt * (22 if moving else 9)
        self.cooldown = max(0.0, self.cooldown - dt)

        # camera eases after the bat
        k = min(1, dt * 5)
        self.cam_x += (self.px - self.cam_x) * k
        self.cam_y += (self.py - self.cam_y) * k

        # --- fade revealed tiles
        f = math.exp(-LIT_FADE * dt)
        for row in self.lit:
            for x in range(len(row)):
                if row[x] > 0.002:
                    row[x] *= f

        # --- faint self-light: you can sense what's right next to you
        ptx, pty = int(self.px), int(self.py)
        for ty in range(pty - 2, pty + 3):
            for tx in range(ptx - 2, ptx + 3):
                if 0 <= tx < self.w and 0 <= ty < self.h:
                    d = math.hypot(tx + 0.5 - self.px, ty + 0.5 - self.py)
                    v = (1 - d / 1.9) * 0.5
                    if v > self.lit[ty][tx]:
                        self.lit[ty][tx] = v
                        self.seen[ty][tx] = 1

        # --- pulses reveal the world as their wavefront passes
        for p in self.pulses:
            p.prev = p.r
            p.r = min(p.max_r, p.r + p.speed * dt)
            R = int(p.r) + 2
            ox, oy = int(p.x), int(p.y)
            for ty in range(max(0, oy - R), min(self.h, oy + R + 1)):
                for tx in range(max(0, ox - R), min(self.w, ox + R + 1)):
                    d = math.hypot(tx + 0.5 - p.x, ty + 0.5 - p.y)
                    if p.prev <= d < p.r:
                        # aim at the nearest point of the tile so corners don't hide their own face
                        qx = clamp(p.x, tx + 0.05, tx + 0.95)
                        qy = clamp(p.y, ty + 0.05, ty + 0.95)
                        if self.los(p.x, p.y, qx, qy, (tx, ty)):
                            s = 1 - 0.55 * d / PULSE_MAX
                            if s > self.lit[ty][tx]:
                                self.lit[ty][tx] = s
                            self.seen[ty][tx] = 1
            for hl in self.hollows:
                d = math.hypot(hl.x - p.x, hl.y - p.y)
                if p.prev <= d < p.r:
                    if self.los(p.x, p.y, hl.x, hl.y):
                        hl.glimpse = 1.0
                    if p.loud and self.state == 'play':
                        self.hear(hl, p.x, p.y)
        self.pulses = [p for p in self.pulses if p.r < p.max_r]

        # --- moths
        for m in self.moths[:]:
            if self.state == 'play' and math.hypot(m[0] - self.px, m[1] - self.py) < 0.55:
                self.moths.remove(m)
                self.audio.play('pickup', 0.8)
                self.pulses.append(Pulse(m[0], m[1], 3.2, loud=False, speed=8))
                for _ in range(24):
                    a, s = random.random() * math.tau, random.uniform(1, 4)
                    self.particles.append([m[0], m[1], math.cos(a) * s, math.sin(a) * s, 1.0])
                if not self.moths:
                    self.exit_open = True
                    self.audio.play('open', 0.7)
                    ex, ey = self.exit[0] + 0.5, self.exit[1] + 0.5
                    self.pulses.append(Pulse(ex, ey, 4.5, loud=False, speed=6))

        for pt in self.particles:
            pt[0] += pt[2] * dt
            pt[1] += pt[3] * dt
            pt[2] *= 0.94
            pt[3] *= 0.94
            pt[4] -= dt * 1.2
        self.particles = [pt for pt in self.particles if pt[4] > 0]

        # --- exit
        if self.state == 'play' and self.exit_open:
            if math.hypot(self.exit[0] + 0.5 - self.px, self.exit[1] + 0.5 - self.py) < 0.6:
                self.state = 'clear'
                self.state_timer = 0.0
                prev = self.best.get(self.level)
                if prev is None or self.echoes < prev:
                    self.best[self.level] = self.echoes

        # --- hollows
        for hl in self.hollows:
            self.update_hollow(hl, dt)

        if self.state in ('dead', 'clear'):
            self.state_timer += dt

    def hear(self, hl, x, y):
        if hl.state == 'chase':
            return
        if hl.state == 'sleep':
            d = math.hypot(hl.x - self.px, hl.y - self.py)
            self.audio.play('wake', 1 - d / 14)
        hl.state = 'hunt'
        hl.path = find_path(self.grid, hl.tile, (int(x), int(y)))

    def update_hollow(self, hl, dt):
        hl.glimpse = max(0.0, hl.glimpse - dt * 0.55)
        hl.phase += dt
        if self.state != 'play':
            return
        dp = math.hypot(hl.x - self.px, hl.y - self.py)

        if hl.state == 'sleep':
            if dp < 1.3:                         # flew right into it
                hl.state = 'chase'
                self.audio.play('wake', 1)
        elif dp < HEAR_CLOSE and self.los(hl.x, hl.y, self.px, self.py):
            if hl.state != 'chase':
                hl.repath = 0
            hl.state = 'chase'

        if hl.state == 'chase':
            hl.repath -= dt
            if hl.repath <= 0:
                hl.path = find_path(self.grid, hl.tile, (int(self.px), int(self.py)))
                hl.repath = 0.3
            if hl.path:
                hl.follow(CHASE_SPEED, dt)
            else:
                dx, dy = self.px - hl.x, self.py - hl.y
                d = math.hypot(dx, dy) or 1
                hl.x += dx / d * CHASE_SPEED * dt
                hl.y += dy / d * CHASE_SPEED * dt
            if dp > 6.0:
                hl.state, hl.timer = 'linger', 3.0
        elif hl.state == 'hunt':
            hl.follow(HUNT_SPEED, dt)
            if not hl.path:
                hl.state, hl.timer = 'linger', 4.0
        elif hl.state == 'linger':
            hl.timer -= dt
            if hl.timer <= 0:
                hl.state = 'sleep'

        if dp < KILL_DIST:
            self.state = 'dead'
            self.state_timer = 0.0
            hl.glimpse = 1.0
            self.audio.play('death', 1)
            self.pulses.append(Pulse(self.px, self.py, 6, loud=False, speed=10))

    def echo(self):
        if self.cooldown > 0:
            return
        self.cooldown = PULSE_COOLDOWN
        self.echoes += 1
        self.pulses.append(Pulse(self.px, self.py, PULSE_MAX))
        self.audio.play('chirp', 0.7)

    # ---------------------------------------------------------------- render
    def world_space(self):
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        glOrtho(self.cam_x - VIEW_W / 2, self.cam_x + VIEW_W / 2,
                self.cam_y + VIEW_H / 2, self.cam_y - VIEW_H / 2, -1, 1)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()

    def screen_space(self):
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        glOrtho(0, WIN_W, WIN_H, 0, -1, 1)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()

    def render(self):
        glClearColor(0.0, 0.0, 0.012, 1)
        glClear(GL_COLOR_BUFFER_BIT)
        if self.state == 'title':
            self.render_title()
        elif self.state == 'pause':
            self.render_world()
            self.overlay(0.0, 0.0, 0.02, 0.72)
            self.render_pause()
        elif self.state == 'levels':
            if self.levels_back == 'pause':
                self.render_world()
                self.overlay(0.0, 0.0, 0.02, 0.8)
            else:
                self.render_rings()
            self.render_levels()
        else:
            self.render_world()
            self.render_hud()
        pygame.display.flip()

    def render_world(self):
        self.world_space()
        additive()
        x0 = max(0, int(self.cam_x - VIEW_W / 2) - 1)
        x1 = min(self.w, int(self.cam_x + VIEW_W / 2) + 2)
        y0 = max(0, int(self.cam_y - VIEW_H / 2) - 1)
        y1 = min(self.h, int(self.cam_y + VIEW_H / 2) + 2)

        def alpha(tx, ty):
            return max(self.lit[ty][tx], self.seen[ty][tx] * MEMORY)

        # wall fill
        glBegin(GL_QUADS)
        for ty in range(y0, y1):
            for tx in range(x0, x1):
                if self.grid[ty][tx]:
                    a = alpha(tx, ty)
                    if a > 0.01:
                        glColor4f(0.15, 0.35, 0.8, a * 0.16)
                        glVertex2f(tx, ty); glVertex2f(tx + 1, ty)
                        glVertex2f(tx + 1, ty + 1); glVertex2f(tx, ty + 1)
        glEnd()

        # sonar contours: only wall edges that face open air
        glLineWidth(2.0)
        glBegin(GL_LINES)
        for ty in range(y0, y1):
            for tx in range(x0, x1):
                if not self.grid[ty][tx]:
                    continue
                a = alpha(tx, ty)
                if a <= 0.01:
                    continue
                glColor4f(0.3 + 0.7 * a * a, 0.7 + 0.3 * a, 1.0, a)
                if not self.is_wall(tx, ty - 1):
                    glVertex2f(tx, ty); glVertex2f(tx + 1, ty)
                if not self.is_wall(tx, ty + 1):
                    glVertex2f(tx, ty + 1); glVertex2f(tx + 1, ty + 1)
                if not self.is_wall(tx - 1, ty):
                    glVertex2f(tx, ty); glVertex2f(tx, ty + 1)
                if not self.is_wall(tx + 1, ty):
                    glVertex2f(tx + 1, ty); glVertex2f(tx + 1, ty + 1)
        glEnd()

        # floor speckle
        glPointSize(2.0)
        glBegin(GL_POINTS)
        for ty in range(y0, y1):
            for tx in range(x0, x1):
                if not self.grid[ty][tx]:
                    a = self.lit[ty][tx]
                    if a > 0.02:
                        glColor4f(0.4, 0.7, 1.0, a * 0.35)
                        glVertex2f(tx + 0.5, ty + 0.5)
        glEnd()

        # echo wavefronts
        glLineWidth(1.5)
        for p in self.pulses:
            if p.loud:
                k = p.r / p.max_r
                ring(p.x, p.y, p.r, (0.5, 0.85, 1.0), (1 - k) * 0.35)
                ring(p.x, p.y, p.r * 0.93, (0.5, 0.85, 1.0), (1 - k) * 0.12)

        # exit
        ex, ey = self.exit[0] + 0.5, self.exit[1] + 0.5
        if self.exit_open:
            pulse = 0.5 + 0.5 * math.sin(self.time * 3)
            glow(ex, ey, 1.6, (0.3, 1.0, 0.6), 0.35 + 0.2 * pulse)
            for i in range(3):
                r = (self.time * 0.6 + i / 3) % 1
                ring(ex, ey, 0.2 + r * 0.9, (0.5, 1.0, 0.7), (1 - r) * 0.8, 32)
        elif self.seen[self.exit[1]][self.exit[0]]:
            ring(ex, ey, 0.32, (0.5, 0.6, 0.7), 0.25, 24)

        # moths: always faintly glowing, these are what you're hunting
        for m in self.moths:
            t = self.time + m[2]
            mx = m[0] + math.sin(t * 2.3) * 0.18
            my = m[1] + math.cos(t * 3.1) * 0.14
            flicker = 0.55 + 0.45 * math.sin(t * 9) * math.sin(t * 4.3)
            glow(mx, my, 0.55, (1.0, 0.75, 0.25), 0.25 + 0.2 * flicker)
            glow(mx, my, 0.12, (1.0, 0.95, 0.7), 0.9)

        for pt in self.particles:
            glow(pt[0], pt[1], 0.09, (1.0, 0.85, 0.4), pt[4])

        for hl in self.hollows:
            self.draw_hollow(hl)

        if self.state != 'dead':
            self.draw_bat()

        # once the exit is open, a faint guide orbits the bat
        if self.exit_open and self.state == 'play':
            a = math.atan2(ey - self.py, ex - self.px)
            gx, gy = self.px + math.cos(a) * 0.8, self.py + math.sin(a) * 0.8
            glColor4f(0.4, 1.0, 0.7, 0.45 + 0.25 * math.sin(self.time * 5))
            glBegin(GL_TRIANGLES)
            glVertex2f(gx + math.cos(a) * 0.16, gy + math.sin(a) * 0.16)
            glVertex2f(gx + math.cos(a + 2.4) * 0.1, gy + math.sin(a + 2.4) * 0.1)
            glVertex2f(gx + math.cos(a - 2.4) * 0.1, gy + math.sin(a - 2.4) * 0.1)
            glEnd()

    def draw_bat(self):
        glow(self.px, self.py, 1.0, (0.55, 0.5, 1.0), 0.16)
        glPushMatrix()
        glTranslatef(self.px, self.py, 0)
        glRotatef(math.degrees(self.face), 0, 0, 1)
        f = math.sin(self.flap)
        glColor4f(0.85, 0.82, 1.0, 0.95)
        glBegin(GL_TRIANGLES)
        for s in (1, -1):
            span = s * (0.24 + 0.17 * f)
            glVertex2f(0.07, 0.03 * s)
            glVertex2f(-0.16, span * 1.35)
            glVertex2f(0.13, span)
            glVertex2f(0.0, 0.03 * s)
            glVertex2f(-0.16, span * 1.35)
            glVertex2f(-0.12, span * 0.5)
        glEnd()
        glBegin(GL_QUADS)
        glVertex2f(0.2, 0); glVertex2f(0.02, 0.07); glVertex2f(-0.16, 0); glVertex2f(0.02, -0.07)
        glEnd()
        glPopMatrix()

    def draw_hollow(self, hl):
        dp = math.hypot(hl.x - self.px, hl.y - self.py)
        vis = hl.glimpse
        awake = hl.state != 'sleep'
        if awake:
            vis = max(vis, 0.2)                 # awake hollows' eyes always glint faintly
        if dp < 2.4:
            vis = max(vis, (1 - dp / 2.4) * 0.9)
        if self.state == 'dead':
            vis = 1.0
        if vis < 0.02:
            return
        x, y, t = hl.x, hl.y, hl.phase
        glow(x, y, 0.85, (0.45, 0.05, 0.3), vis * 0.6)
        # drifting tendrils
        glLineWidth(1.5)
        for i in range(7):
            a0 = i / 7 * math.tau + t * 0.4
            glBegin(GL_LINE_STRIP)
            for j in range(7):
                r = 0.12 + j * 0.09
                a = a0 + math.sin(t * 2.0 + j * 0.7 + i) * 0.35
                glColor4f(0.7, 0.15, 0.45, vis * 0.6 * (1 - j / 7))
                glVertex2f(x + math.cos(a) * r, y + math.sin(a) * r)
            glEnd()
        if awake:
            for s in (-1, 1):
                glow(x + s * 0.13, y - 0.04, 0.16, (1.0, 0.1, 0.1), min(1.0, vis * 2.2))
                glow(x + s * 0.13, y - 0.04, 0.05, (1.0, 0.7, 0.6), min(1.0, vis * 2.5))
        else:
            glColor4f(0.9, 0.3, 0.4, vis * 0.8)
            glBegin(GL_LINES)
            for s in (-1, 1):
                glVertex2f(x + s * 0.06, y - 0.03); glVertex2f(x + s * 0.2, y - 0.03)
            glEnd()

    # ---------------------------------------------------------------- text / HUD
    def draw_text(self, text, x, y, size=30, color=(190, 225, 255), center=False, alpha=1.0):
        key = (text, size, color)
        if key not in self.text_cache:
            if len(self.text_cache) > 400:
                self.text_cache.clear()
            font = self.fonts.get(size)
            if font is None:
                font = self.fonts[size] = pygame.font.Font(None, size)
            surf = font.render(text, True, color)
            self.text_cache[key] = (pygame.image.tostring(surf, 'RGBA', True), surf.get_width(), surf.get_height())
        data, w, h = self.text_cache[key]
        if center:
            x -= w / 2
        if x < 0 or alpha <= 0:
            return w, h
        normal_blend()
        glPixelTransferf(GL_ALPHA_SCALE, alpha)
        glWindowPos2d(x, WIN_H - y - h)
        glDrawPixels(w, h, GL_RGBA, GL_UNSIGNED_BYTE, data)
        glPixelTransferf(GL_ALPHA_SCALE, 1.0)
        return w, h

    def overlay(self, r, g, b, a):
        self.screen_space()
        normal_blend()
        glColor4f(r, g, b, a)
        glBegin(GL_QUADS)
        glVertex2f(0, 0); glVertex2f(WIN_W, 0); glVertex2f(WIN_W, WIN_H); glVertex2f(0, WIN_H)
        glEnd()

    def render_hud(self):
        self.draw_text(f"DEPTH {self.level}", 24, 18, 32, (150, 200, 255))
        got = self.total_moths - len(self.moths)
        self.draw_text(f"MOTHS  {got}/{self.total_moths}", 24, 50, 28, (255, 210, 120))
        self.draw_text(f"ECHOES {self.echoes}", 24, 76, 28, (150, 220, 255))
        self.draw_text("ESC  pause", WIN_W - 120, WIN_H - 34, 24, (110, 130, 160))
        awake = sum(1 for h in self.hollows if h.state != 'sleep')
        if awake:
            self.draw_text(f"{awake} HOLLOW{'S' if awake > 1 else ''} STIRRING", WIN_W - 260, 18, 28, (255, 90, 110),
                           alpha=0.6 + 0.4 * math.sin(self.time * 4))
        if self.exit_open and self.state == 'play':
            self.draw_text("The way out is open. Follow the green.", WIN_W / 2, WIN_H - 50, 30, (140, 255, 190),
                           center=True, alpha=0.8)
        if self.state == 'play' and self.hint > 0:
            a = min(1.0, self.hint / 1.5)
            self.draw_text("SPACE to echo.   The Hollows hear it too.", WIN_W / 2, WIN_H - 90, 32,
                           (200, 225, 255), center=True, alpha=a)
            self.draw_text("Collect every moth, then find the exit.", WIN_W / 2, WIN_H - 58, 26,
                           (170, 190, 220), center=True, alpha=a)

        if self.state == 'dead':
            t = self.state_timer
            self.overlay(0.35, 0.0, 0.03, max(0.0, 0.55 - t * 0.5))
            a = min(1.0, t * 1.5)
            self.draw_text("THE DARK HEARD YOU", WIN_W / 2, WIN_H / 2 - 40, 64, (255, 90, 110), center=True, alpha=a)
            self.draw_text("ENTER to try this cave again", WIN_W / 2, WIN_H / 2 + 25, 30,
                           (220, 200, 210), center=True, alpha=a)
        elif self.state == 'clear':
            a = min(1.0, self.state_timer * 1.5)
            self.overlay(0.0, 0.05, 0.03, min(0.5, self.state_timer * 0.5))
            self.draw_text("YOU SLIPPED THROUGH", WIN_W / 2, WIN_H / 2 - 70, 64, (140, 255, 190), center=True, alpha=a)
            self.draw_text(f"{self.echoes} echoes   ·   {self.level_time:.1f}s", WIN_W / 2, WIN_H / 2 - 5, 32,
                           (210, 235, 255), center=True, alpha=a)
            rank = "SILENT AS STONE" if self.echoes <= 3 else "QUIET WINGS" if self.echoes <= 8 \
                else "A NOISY FLIGHT" if self.echoes <= 15 else "THE CAVE KNOWS YOUR NAME"
            self.draw_text(rank, WIN_W / 2, WIN_H / 2 + 30, 30, (255, 210, 120), center=True, alpha=a)
            self.draw_text("ENTER to descend deeper", WIN_W / 2, WIN_H / 2 + 80, 28, (180, 200, 230),
                           center=True, alpha=a)

    def render_rings(self):
        self.screen_space()
        additive()
        glLineWidth(2.0)
        for x, y, r in self.title_rings:
            ring(x, y, r, (0.45, 0.8, 1.0), (1 - r / 420) * 0.4, 72)

    # ---------------------------------------------------------------- menus
    def menu_items(self):
        if self.state == 'title':
            return ['PLAY', 'SELECT LEVEL', 'EXIT GAME']
        return ['RESUME', 'RESTART LEVEL', 'SELECT LEVEL', 'MAIN MENU', 'EXIT GAME']

    def draw_menu(self, items, y0, spacing=54):
        self.hit = []
        cx = WIN_W / 2
        for i, item in enumerate(items):
            y = y0 + i * spacing
            selected = i == self.sel
            if selected:
                self.screen_space()
                additive()
                glBegin(GL_QUADS)
                for side in (-1, 1):            # bar that fades out toward both ends
                    glColor4f(0.3, 0.6, 1.0, 0.25); glVertex2f(cx, y - 10)
                    glColor4f(0.3, 0.6, 1.0, 0.0); glVertex2f(cx + side * 240, y - 10)
                    glVertex2f(cx + side * 240, y + 36)
                    glColor4f(0.3, 0.6, 1.0, 0.25); glVertex2f(cx, y + 36)
                glEnd()
            color = (255, 220, 140) if selected else (150, 175, 210)
            if item == 'EXIT GAME' and selected:
                color = (255, 120, 140)
            w, h = self.draw_text(item, cx, y, 40, color, center=True)
            if selected:                         # little sonar chevrons either side
                self.screen_space()
                additive()
                a = 0.6 + 0.4 * math.sin(self.time * 6)
                glColor4f(1.0, 0.85, 0.5, a)
                glBegin(GL_TRIANGLES)
                for side in (-1, 1):
                    bx = cx + side * (w / 2 + 26)
                    glVertex2f(bx + side * 10, y + h / 2)
                    glVertex2f(bx - side * 4, y + h / 2 - 9)
                    glVertex2f(bx - side * 4, y + h / 2 + 9)
                glEnd()
            self.hit.append(((cx - 240, y - 10, 480, 46), i))

    def render_pause(self):
        cx = WIN_W / 2
        self.draw_text("PAUSED", cx, 95, 84, (200, 230, 255), center=True)
        self.draw_text(f"DEPTH {self.level}", cx, 168, 48, (150, 200, 255), center=True)
        got = self.total_moths - len(self.moths)
        self.draw_text(f"Moths {got}/{self.total_moths}      Echoes {self.echoes}      Time {self.level_time:.0f}s",
                       cx, 214, 28, (170, 190, 220), center=True)
        self.draw_menu(self.menu_items(), 300)
        self.draw_text("Arrows / mouse to choose   -   ENTER to confirm   -   ESC to resume",
                       cx, WIN_H - 48, 24, (120, 140, 170), center=True)

    def render_levels(self):
        cx = WIN_W / 2
        self.draw_text("SELECT DEPTH", cx, 80, 76, (200, 230, 255), center=True)
        self.draw_text("Every depth is always the same cave. Deeper caves are bigger and hungrier.",
                       cx, 148, 28, (150, 175, 210), center=True)
        cols, bw, bh, gap = 6, 140, 118, 24
        x0 = cx - (cols * bw + (cols - 1) * gap) / 2
        y0 = 230
        self.hit = []
        for i in range(LEVEL_COUNT):
            n = i + 1
            x = x0 + (i % cols) * (bw + gap)
            y = y0 + (i // cols) * (bh + gap)
            sel = i == self.level_sel
            current = self.levels_back == 'pause' and n == self.level
            best = self.best.get(n)
            self.screen_space()
            additive()
            if sel:
                glow(x + bw / 2, y + bh / 2, bw * 0.9, (0.3, 0.6, 1.0), 0.35)
            col = (0.4, 1.0, 0.6) if current else (1.0, 0.85, 0.5) if sel else (0.4, 0.65, 1.0)
            glLineWidth(2.0)
            glColor4f(col[0], col[1], col[2], 0.95 if sel else 0.5)
            glBegin(GL_LINE_LOOP)
            glVertex2f(x, y); glVertex2f(x + bw, y); glVertex2f(x + bw, y + bh); glVertex2f(x, y + bh)
            glEnd()
            num_col = (255, 220, 140) if sel else (140, 255, 180) if current else (190, 215, 245)
            self.draw_text(str(n), x + bw / 2, y + 14, 64, num_col, center=True)
            L = min(n, 8)
            self.draw_text(f"{2 + L} moths  {min(1 + L, 10)} hollows", x + bw / 2, y + 68, 20,
                           (150, 170, 200), center=True)
            if best is not None:
                self.draw_text(f"best: {best} echoes", x + bw / 2, y + 90, 20, (255, 210, 120), center=True)
            elif current:
                self.draw_text("you are here", x + bw / 2, y + 90, 20, (140, 255, 180), center=True)
            else:
                self.draw_text("unexplored", x + bw / 2, y + 90, 20, (100, 115, 140), center=True)
            self.hit.append(((x, y, bw, bh), i))
        self.draw_text("Arrows / mouse to choose   -   ENTER to dive in   -   ESC to go back",
                       cx, WIN_H - 48, 24, (120, 140, 170), center=True)

    def render_title(self):
        self.render_rings()
        cx, cy = WIN_W / 2, WIN_H / 2
        # a lonely bat silhouette breathing in the middle
        glow(cx, cy - 150, 120, (0.5, 0.45, 1.0), 0.12 + 0.05 * math.sin(self.time * 2))
        self.draw_text("E  C  H  O", cx, cy - 175, 120, (200, 230, 255), center=True)
        self.draw_text("You are a blind bat. Sound is your sight.", cx, cy - 60, 34, (170, 205, 240), center=True)
        self.draw_text("Sound is also how they find you.", cx, cy - 25, 34, (255, 110, 130), center=True)
        self.draw_text("WASD / Arrows  -  fly          SPACE  -  echo", cx, cy + 50, 28, (150, 175, 210), center=True)
        self.draw_text("Collect the moths.  Find the way out.  Use as few echoes as you dare.", cx, cy + 82, 26,
                       (150, 175, 210), center=True)
        self.draw_menu(self.menu_items(), cy + 140)

    # ---------------------------------------------------------------- input
    def open_pause(self):
        self.paused_from = self.state
        self.state = 'pause'
        self.sel = 0
        self.hit = []

    def open_levels(self):
        self.levels_back = self.state
        self.level_sel = clamp(self.level - 1, 0, LEVEL_COUNT - 1)
        self.state = 'levels'
        self.hit = []

    def confirm(self):
        """Activate the highlighted menu entry. Returns False to quit the game."""
        if self.state == 'levels':
            self.start_level(self.level_sel + 1)
            return True
        item = self.menu_items()[self.sel]
        self.hit = []
        if item == 'PLAY':
            self.start_level(1)
        elif item == 'RESUME':
            self.state = self.paused_from
        elif item == 'RESTART LEVEL':
            self.start_level(self.level)
        elif item == 'SELECT LEVEL':
            self.open_levels()
        elif item == 'MAIN MENU':
            self.state = 'title'
            self.sel = 0
        elif item == 'EXIT GAME':
            return False
        return True

    def key(self, k):
        up, down = k in (K_UP, K_w), k in (K_DOWN, K_s)
        left, right = k in (K_LEFT, K_a), k in (K_RIGHT, K_d)
        if self.state in ('title', 'pause'):
            n = len(self.menu_items())
            if up:
                self.sel = (self.sel - 1) % n
            elif down:
                self.sel = (self.sel + 1) % n
            elif k in (K_RETURN, K_SPACE):
                return self.confirm()
            elif k in (K_ESCAPE, K_p):
                if self.state == 'pause':
                    self.state = self.paused_from
                else:
                    return False
        elif self.state == 'levels':
            step = -1 if left else 1 if right else -6 if up else 6 if down else 0
            if step:
                self.level_sel = clamp(self.level_sel + step, 0, LEVEL_COUNT - 1)
            elif k in (K_RETURN, K_SPACE):
                return self.confirm()
            elif k == K_ESCAPE:
                self.state = self.levels_back
                self.sel = self.menu_items().index('SELECT LEVEL')
                self.hit = []
        elif self.state == 'play':
            if k == K_SPACE:
                self.echo()
            elif k in (K_ESCAPE, K_p):
                self.open_pause()
        elif self.state == 'dead':
            if k in (K_RETURN, K_r, K_SPACE) and self.state_timer > 0.6:
                self.start_level(self.level)       # same cave, fresh attempt
            elif k in (K_ESCAPE, K_p):
                self.open_pause()
        elif self.state == 'clear':
            if k in (K_RETURN, K_SPACE) and self.state_timer > 0.6:
                self.start_level(self.level + 1)
            elif k in (K_ESCAPE, K_p):
                self.open_pause()
        return True

    def hovered(self, pos):
        for (x, y, w, h), i in self.hit:
            if x <= pos[0] < x + w and y <= pos[1] < y + h:
                return i
        return None

    def mouse_move(self, pos):
        if self.state not in ('title', 'pause', 'levels'):
            return
        i = self.hovered(pos)
        if i is not None:
            if self.state == 'levels':
                self.level_sel = i
            else:
                self.sel = i

    def mouse_click(self, pos):
        if self.state not in ('title', 'pause', 'levels'):
            return True
        i = self.hovered(pos)
        if i is None:
            return True
        self.mouse_move(pos)
        return self.confirm()


def main():
    pygame.init()
    pygame.display.set_caption("ECHO")
    pygame.display.set_mode((WIN_W, WIN_H), DOUBLEBUF | OPENGL)
    glDisable(GL_DEPTH_TEST)
    glEnable(GL_BLEND)
    glEnable(GL_LINE_SMOOTH)
    glEnable(GL_POINT_SMOOTH)
    glViewport(0, 0, WIN_W, WIN_H)

    game = Game()
    clock = pygame.time.Clock()
    running = True
    while running:
        dt = min(clock.tick(60) / 1000.0, 0.05)
        for e in pygame.event.get():
            if e.type == QUIT:
                running = False
            elif e.type == KEYDOWN:
                running = game.key(e.key) and running
            elif e.type == MOUSEMOTION:
                game.mouse_move(e.pos)
            elif e.type == MOUSEBUTTONDOWN and e.button == 1:
                running = game.mouse_click(e.pos) and running
        game.update(dt, pygame.key.get_pressed())
        game.render()
    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()
