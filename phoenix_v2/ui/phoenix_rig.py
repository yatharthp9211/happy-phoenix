"""60 FPS Procedural 2D Game-Character Rig for PHOENIX v2 (PyQt6 QPainter).

Zero VRAM, zero Chromium overhead, zero baked GIF loops:
  - Global Windows cursor tracking (QCursor.pos()) with 2.5D spherical parallax
  - Continuous spring/lerp emotion morphing across 7 moods (no snapping)
  - Independent hinged flame wings, swaying tail, head crest, and specular glass body
  - Natural randomized blinking, click/poke squash-and-stretch, fast-shake excitement,
    typing-focus glance, pendulum notification bell, sliding headphones, and particles
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any, Optional

try:
    from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal  # type: ignore
    from PyQt6.QtGui import (  # type: ignore
        QBrush,
        QColor,
        QCursor,
        QFont,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QRadialGradient,
    )
    from PyQt6.QtWidgets import QWidget  # type: ignore

    HAS_PYQT6 = True
except ImportError:
    HAS_PYQT6 = False


@dataclass
class MoodTargets:
    flame_rgb: tuple[float, float, float]
    glow_rgb: tuple[float, float, float]
    eye_rgb: tuple[float, float, float]
    eye_open: float          # 0.0 (closed) -> 1.0 (normal) -> 1.25 (wide)
    happy_curve: float       # 0.0 (round) -> 1.0 (laughing crescent ^ ^)
    brow_l: float            # degrees
    brow_r: float            # degrees
    starry: float            # 0.0 -> 1.0 starry pupil sparkle
    wink_r: float            # 0.0 -> 1.0 right eye wink
    beak_open: float         # 0.0 -> 1.0
    wing_rest: float         # base angle in degrees
    wing_amp: float          # flap amplitude in degrees
    wing_speed: float        # radians/sec
    bob_amp: float           # vertical float pixels
    bob_speed: float         # radians/sec
    blush: float             # 0.0 -> 1.0
    headphones: float        # 0.0 -> 1.0
    bell: float              # 0.0 -> 1.0
    label: str
    accent_hex: str
    quips: tuple[str, ...]


MOOD_PRESETS: dict[str, MoodTargets] = {
    "idle": MoodTargets(
        flame_rgb=(255, 148, 52),
        glow_rgb=(251, 146, 60),
        eye_rgb=(72, 232, 255),
        eye_open=0.95,
        happy_curve=0.38,
        brow_l=-4.0,
        brow_r=4.0,
        starry=0.0,
        wink_r=0.0,
        beak_open=0.25,
        wing_rest=10.0,
        wing_amp=11.0,
        wing_speed=3.4,
        bob_amp=3.2,
        bob_speed=2.4,
        blush=0.35,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Chilling",
        accent_hex="#f59e0b",
        quips=(
            "Hehe, I'm awake! Got something fun for me?",
            "Watching your cursor... whatcha clicking?",
            "All quiet on the laptop front!",
        ),
    ),
    "thinking": MoodTargets(
        flame_rgb=(96, 165, 250),
        glow_rgb=(139, 92, 246),
        eye_rgb=(110, 235, 255),
        eye_open=0.92,
        happy_curve=0.0,
        brow_l=14.0,
        brow_r=-18.0,
        starry=0.15,
        wink_r=0.0,
        beak_open=0.0,
        wing_rest=-8.0,
        wing_amp=6.0,
        wing_speed=2.2,
        bob_amp=2.6,
        bob_speed=2.0,
        blush=0.0,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Thinking...",
        accent_hex="#38bdf8",
        quips=(
            "Hmm, connecting the dots...",
            "Let me cook up the cleanest plan!",
        ),
    ),
    "working": MoodTargets(
        flame_rgb=(245, 158, 11),
        glow_rgb=(16, 185, 129),
        eye_rgb=(52, 245, 220),
        eye_open=1.08,
        happy_curve=0.1,
        brow_l=16.0,
        brow_r=-16.0,
        starry=1.0,
        wink_r=0.0,
        beak_open=0.55,
        wing_rest=22.0,
        wing_amp=24.0,
        wing_speed=9.5,
        bob_amp=4.5,
        bob_speed=6.2,
        blush=0.2,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Zooming!",
        accent_hex="#10b981",
        quips=(
            "Zooming through your steps!",
            "Hands on keyboard, watch me go!",
        ),
    ),
    "alert": MoodTargets(
        flame_rgb=(251, 113, 133),
        glow_rgb=(251, 191, 36),
        eye_rgb=(96, 238, 255),
        eye_open=1.22,
        happy_curve=0.0,
        brow_l=-14.0,
        brow_r=14.0,
        starry=0.2,
        wink_r=0.0,
        beak_open=0.65,
        wing_rest=28.0,
        wing_amp=18.0,
        wing_speed=7.8,
        bob_amp=4.0,
        bob_speed=5.5,
        blush=0.25,
        headphones=0.0,
        bell=1.0,
        label="PHOENIX · Psst! Check this",
        accent_hex="#fb7185",
        quips=(
            "Ooh, someone texted! Want me to send this draft?",
            "Holding a risky action for your thumbs-up!",
        ),
    ),
    "sleepy": MoodTargets(
        flame_rgb=(192, 132, 252),
        glow_rgb=(167, 139, 250),
        eye_rgb=(125, 211, 252),
        eye_open=0.10,
        happy_curve=0.25,
        brow_l=-8.0,
        brow_r=8.0,
        starry=0.0,
        wink_r=0.0,
        beak_open=0.0,
        wing_rest=-38.0,
        wing_amp=4.0,
        wing_speed=1.3,
        bob_amp=2.0,
        bob_speed=1.2,
        blush=0.45,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Snoozing",
        accent_hex="#a78bfa",
        quips=(
            "Zzz... wake me up when the charger's plugged in!",
            "Cozy power-nap mode engaged.",
        ),
    ),
    "celebrate": MoodTargets(
        flame_rgb=(250, 204, 21),
        glow_rgb=(244, 114, 182),
        eye_rgb=(72, 240, 255),
        eye_open=0.95,
        happy_curve=1.0,
        brow_l=-12.0,
        brow_r=12.0,
        starry=0.8,
        wink_r=0.0,
        beak_open=0.95,
        wing_rest=42.0,
        wing_amp=22.0,
        wing_speed=8.8,
        bob_amp=5.8,
        bob_speed=7.0,
        blush=0.85,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Nailed It!",
        accent_hex="#facc15",
        quips=(
            "Boom! Task crushed!",
            "We make a pretty unstoppable team!",
        ),
    ),
    "listening": MoodTargets(
        flame_rgb=(255, 162, 64),
        glow_rgb=(34, 211, 238),
        eye_rgb=(56, 238, 255),
        eye_open=0.98,
        happy_curve=0.45,
        brow_l=-6.0,
        brow_r=6.0,
        starry=0.2,
        wink_r=0.95,
        beak_open=0.45,
        wing_rest=16.0,
        wing_amp=15.0,
        wing_speed=5.4,
        bob_amp=4.2,
        bob_speed=5.2,
        blush=0.5,
        headphones=1.0,
        bell=0.0,
        label="PHOENIX · Vibing & Listening",
        accent_hex="#22d3ee",
        quips=(
            "All ears — drop a voice note or command!",
            "Vibing in the background, ready whenever you are!",
        ),
    ),
    "waiting_user": MoodTargets(
        flame_rgb=(251, 191, 36),
        glow_rgb=(168, 85, 247),
        eye_rgb=(125, 211, 252),
        eye_open=1.18,
        happy_curve=0.22,
        brow_l=-14.0,
        brow_r=10.0,
        starry=0.45,
        wink_r=0.0,
        beak_open=0.35,
        wing_rest=14.0,
        wing_amp=8.0,
        wing_speed=3.0,
        bob_amp=3.8,
        bob_speed=3.0,
        blush=0.45,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Waiting for You",
        accent_hex="#a855f7",
        quips=(
            "Waiting on your quick reply — tap a chip or type it!",
            "Need one quick detail before I finish this!",
        ),
    ),
    "loading_app": MoodTargets(
        flame_rgb=(56, 189, 248),
        glow_rgb=(20, 184, 166),
        eye_rgb=(103, 232, 249),
        eye_open=0.78,
        happy_curve=0.10,
        brow_l=4.0,
        brow_r=-4.0,
        starry=0.20,
        wink_r=0.0,
        beak_open=0.08,
        wing_rest=18.0,
        wing_amp=14.0,
        wing_speed=4.2,
        bob_amp=4.4,
        bob_speed=3.8,
        blush=0.10,
        headphones=0.0,
        bell=0.0,
        label="PHOENIX · Waiting for App...",
        accent_hex="#06b6d4",
        quips=(
            "App is still warming up... hanging tight!",
            "Waiting for the window to finish loading...",
        ),
    ),
}


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


if HAS_PYQT6:

    class PhoenixRigWidget(QWidget):
        """Real-time 60 FPS rigged Phoenix companion with cursor tracking & smooth moods."""

        poked = pyqtSignal(str)

        def __init__(self, size: int = 58, parent: Optional[QWidget] = None) -> None:
            super().__init__(parent)
            self._size = size
            self.setFixedSize(size + 20, size + 16)
            self.setCursor(Qt.CursorShape.PointingHandCursor)

            self._mood_name = "idle"
            self._target = MOOD_PRESETS["idle"]

            # Live interpolated state (starts matching idle)
            self._s: dict[str, float] = {
                "fr": self._target.flame_rgb[0],
                "fg": self._target.flame_rgb[1],
                "fb": self._target.flame_rgb[2],
                "gr": self._target.glow_rgb[0],
                "gg": self._target.glow_rgb[1],
                "gb": self._target.glow_rgb[2],
                "er": self._target.eye_rgb[0],
                "eg": self._target.eye_rgb[1],
                "eb": self._target.eye_rgb[2],
                "eye_open": self._target.eye_open,
                "happy_curve": self._target.happy_curve,
                "brow_l": self._target.brow_l,
                "brow_r": self._target.brow_r,
                "starry": self._target.starry,
                "wink_r": self._target.wink_r,
                "beak_open": self._target.beak_open,
                "wing_rest": self._target.wing_rest,
                "wing_amp": self._target.wing_amp,
                "wing_speed": self._target.wing_speed,
                "bob_amp": self._target.bob_amp,
                "bob_speed": self._target.bob_speed,
                "blush": self._target.blush,
                "headphones": self._target.headphones,
                "bell": self._target.bell,
            }

            # Physics & autonomous life timers
            self._time = 0.0
            self._wing_phase = 0.0
            self._bob_phase = 0.0
            self._look_x = 0.0
            self._look_y = 0.0
            self._last_cursor_x = 0.0
            self._shake_energy = 0.0

            # Spring squash-and-stretch on poke/mood change
            self._bounce = 0.0
            self._poke_wink = 0.0
            self._typing_focus = 0.0

            # Natural blinking
            self._blink_val = 0.0
            self._blink_timer = random.uniform(2.2, 4.8)
            self._blink_phase = 0.0  # >0 while mid-blink

            # Live particles (sparkles, confetti, Zzz, music notes)
            self._particles: list[dict[str, Any]] = []

            self._timer = QTimer(self)
            self._timer.setTimerType(Qt.TimerType.CoarseTimer)
            self._timer.timeout.connect(self._tick)
            self._timer.start(25)  # ~40 FPS coarse timer (avoids Win32 precise-timer exhaustion)

        @property
        def mood(self) -> str:
            return self._mood_name

        def set_mood(self, mood: str) -> None:
            if mood not in MOOD_PRESETS:
                mood = "idle"
            if mood != self._mood_name:
                self._mood_name = mood
                self._target = MOOD_PRESETS[mood]
                self._bounce = max(self._bounce, 0.85)
                self._spawn_particles(8 if mood == "celebrate" else 4)

        def nudge_typing(self) -> None:
            """Called when the user types in chat so Phoenix glances playfully down."""
            self._typing_focus = 1.0

        def mousePressEvent(self, _ev: Any) -> None:
            self._bounce = 1.4
            self._poke_wink = 1.0
            self._spawn_particles(10)
            quip = random.choice(self._target.quips)
            self.poked.emit(quip)
            if _ev is not None:
                _ev.accept()

        def _spawn_particles(self, count: int) -> None:
            cx, cy = self.width() / 2.0, self.height() / 2.0
            for _ in range(count):
                ang = random.uniform(0, math.tau)
                spd = random.uniform(0.5, 1.8)
                kind = "star"
                if self._mood_name == "sleepy":
                    kind = "zzz"
                elif self._mood_name == "celebrate":
                    kind = "confetti"
                elif self._mood_name == "listening":
                    kind = "note"
                palette = [
                    QColor(int(self._s["fr"]), int(self._s["fg"]), int(self._s["fb"])),
                    QColor(int(self._s["er"]), int(self._s["eg"]), int(self._s["eb"])),
                    QColor(int(self._s["gr"]), int(self._s["gg"]), int(self._s["gb"])),
                ]
                if kind == "confetti":
                    palette.extend([QColor("#f472b6"), QColor("#34d399"), QColor("#facc15"), QColor("#38bdf8")])
                self._particles.append(
                    {
                        "x": cx + math.cos(ang) * (self._size * 0.25),
                        "y": cy + math.sin(ang) * (self._size * 0.2),
                        "vx": math.cos(ang) * spd * (0.3 if kind in ("zzz", "note") else 1.0),
                        "vy": (-abs(spd) * 0.7) if kind in ("zzz", "note") else (math.sin(ang) * spd - 0.5),
                        "life": 1.0,
                        "r": random.uniform(2.0, 4.2),
                        "kind": kind,
                        "color": random.choice(palette),
                    }
                )

        def _tick(self) -> None:
            dt = 0.016
            self._time += dt

            # 1. Smoothly interpolate all emotion parameters toward target mood
            k = 0.11  # smooth ~150-220ms emotional blend
            t = self._target
            self._s["fr"] = _lerp(self._s["fr"], t.flame_rgb[0], k)
            self._s["fg"] = _lerp(self._s["fg"], t.flame_rgb[1], k)
            self._s["fb"] = _lerp(self._s["fb"], t.flame_rgb[2], k)
            self._s["gr"] = _lerp(self._s["gr"], t.glow_rgb[0], k)
            self._s["gg"] = _lerp(self._s["gg"], t.glow_rgb[1], k)
            self._s["gb"] = _lerp(self._s["gb"], t.glow_rgb[2], k)
            self._s["er"] = _lerp(self._s["er"], t.eye_rgb[0], k)
            self._s["eg"] = _lerp(self._s["eg"], t.eye_rgb[1], k)
            self._s["eb"] = _lerp(self._s["eb"], t.eye_rgb[2], k)
            for key, attr in (
                ("eye_open", t.eye_open),
                ("happy_curve", t.happy_curve),
                ("brow_l", t.brow_l),
                ("brow_r", t.brow_r),
                ("starry", t.starry),
                ("wink_r", t.wink_r),
                ("beak_open", t.beak_open),
                ("wing_rest", t.wing_rest),
                ("wing_amp", t.wing_amp),
                ("wing_speed", t.wing_speed),
                ("bob_amp", t.bob_amp),
                ("bob_speed", t.bob_speed),
                ("blush", t.blush),
                ("headphones", t.headphones),
                ("bell", t.bell),
            ):
                self._s[key] = _lerp(self._s[key], attr, k)

            # 2. Advance wing & bob phases continuously (no phase jump on mood switch!)
            extra_speed = 1.0 + self._shake_energy * 1.4
            self._wing_phase += dt * self._s["wing_speed"] * extra_speed
            self._bob_phase += dt * self._s["bob_speed"]

            # 3. Global cursor tracking + fast-shake excitement
            gpos = QCursor.pos()
            center_global = self.mapToGlobal(self.rect().center())
            dx = gpos.x() - center_global.x()
            dy = gpos.y() - center_global.y()
            dist = math.hypot(dx, dy) + 1e-5
            scale = min(1.0, dist / 260.0)
            target_lx = (dx / dist) * scale
            target_ly = (dy / dist) * scale

            # Override gaze gently when thinking or typing
            if self._mood_name == "thinking":
                target_lx = target_lx * 0.4 - 0.35
                target_ly = target_ly * 0.4 - 0.45
            elif self._typing_focus > 0.05:
                target_ly = _lerp(target_ly, 0.72, self._typing_focus * 0.7)

            self._look_x = _lerp(self._look_x, _clamp(target_lx, -1.0, 1.0), 0.16)
            self._look_y = _lerp(self._look_y, _clamp(target_ly, -1.0, 1.0), 0.16)

            # Detect playful cursor shake near mascot
            cursor_vx = abs(gpos.x() - self._last_cursor_x)
            self._last_cursor_x = float(gpos.x())
            if dist < 240 and cursor_vx > 55:
                self._shake_energy = min(1.0, self._shake_energy + 0.18)
                if random.random() < 0.25:
                    self._spawn_particles(1)
            else:
                self._shake_energy = max(0.0, self._shake_energy - 0.04)

            # 4. Decay poke bounce, wink, typing focus
            self._bounce = max(0.0, self._bounce - 0.06)
            self._poke_wink = max(0.0, self._poke_wink - 0.04)
            self._typing_focus = max(0.0, self._typing_focus - 0.02)

            # 5. Natural blinking
            if self._blink_phase > 0.0:
                self._blink_phase += dt * 7.5
                if self._blink_phase >= math.pi:
                    self._blink_phase = 0.0
                    self._blink_val = 0.0
                    self._blink_timer = random.uniform(2.4, 5.2)
                else:
                    self._blink_val = math.sin(self._blink_phase)
            else:
                self._blink_timer -= dt
                if self._blink_timer <= 0.0 and self._mood_name != "sleepy":
                    self._blink_phase = 0.01

            # 6. Ambient mood particles
            rate = {"idle": 0.02, "thinking": 0.05, "working": 0.12, "alert": 0.06, "sleepy": 0.03, "celebrate": 0.16, "listening": 0.05}.get(
                self._mood_name, 0.02
            )
            if random.random() < rate:
                self._spawn_particles(1)

            alive = []
            for pt in self._particles:
                pt["x"] += pt["vx"]
                pt["y"] += pt["vy"]
                if pt["kind"] == "confetti":
                    pt["vy"] += 0.06
                pt["life"] -= 0.026
                if pt["life"] > 0:
                    alive.append(pt)
            self._particles = alive
            self.update()

        def paintEvent(self, _ev: Any) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)

            cx = self.width() / 2.0
            cy = self.height() / 2.0 + 1.0
            r = self._size * 0.34

            bob_y = math.sin(self._bob_phase) * self._s["bob_amp"]
            squash_x = 1.0 + math.sin(self._bounce * math.pi) * 0.18
            squash_y = 1.0 - math.sin(self._bounce * math.pi) * 0.15
            head_tilt = self._look_x * 6.5 + math.sin(self._bob_phase * 0.7) * 2.2

            flame_col = QColor(int(self._s["fr"]), int(self._s["fg"]), int(self._s["fb"]))
            glow_col = QColor(int(self._s["gr"]), int(self._s["gg"]), int(self._s["gb"]))
            eye_col = QColor(int(self._s["er"]), int(self._s["eg"]), int(self._s["eb"]))

            # --- Layer 0: Soft Dynamic Mood Aura ---
            aura = QRadialGradient(QPointF(cx, cy + bob_y), r * 1.95)
            c0 = QColor(glow_col)
            c0.setAlpha(115)
            aura.setColorAt(0.0, c0)
            c1 = QColor(glow_col)
            c1.setAlpha(0)
            aura.setColorAt(1.0, c1)
            p.setBrush(QBrush(aura))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx, cy + bob_y), r * 1.95, r * 1.95)

            p.save()
            p.translate(cx, cy + bob_y)
            p.rotate(head_tilt)
            p.scale(squash_x, squash_y)

            # Parallax offsets
            px_back = -self._look_x * r * 0.12
            py_back = -self._look_y * r * 0.10
            px_face = self._look_x * r * 0.22
            py_face = self._look_y * r * 0.18

            # --- Layer 1: Swaying Tail Flame ---
            self._draw_tail(p, r, px_back, py_back, flame_col)

            # --- Layer 2: Hinged Left & Right Flame Wings ---
            flap = math.sin(self._wing_phase) * self._s["wing_amp"]
            wing_angle = self._s["wing_rest"] + flap
            self._draw_wing(p, -r * 0.84 + px_back, r * 0.05 + py_back, r, -wing_angle, True, flame_col, glow_col)
            self._draw_wing(p, r * 0.84 + px_back, r * 0.05 + py_back, r, wing_angle, False, flame_col, glow_col)

            # --- Layer 3: Glossy 3D Obsidian-Glass Body Orb ---
            body_grad = QRadialGradient(QPointF(-r * 0.35 - px_face * 0.3, -r * 0.42 - py_face * 0.3), r * 1.45)
            body_grad.setColorAt(0.0, QColor(58, 66, 86))
            body_grad.setColorAt(0.38, QColor(22, 24, 34))
            body_grad.setColorAt(0.82, QColor(11, 13, 20))
            body_grad.setColorAt(1.0, QColor(int(flame_col.red() * 0.45), int(flame_col.green() * 0.35), int(flame_col.blue() * 0.3)))
            p.setBrush(QBrush(body_grad))
            p.setPen(QPen(QColor(255, 255, 255, 35), 0.9))
            p.drawEllipse(QPointF(0, 0), r, r * 0.96)

            # Warm inner flame belly reflection
            belly = QRadialGradient(QPointF(0, r * 0.55), r * 0.85)
            bc0 = QColor(flame_col)
            bc0.setAlpha(130)
            belly.setColorAt(0.0, bc0)
            bc1 = QColor(flame_col)
            bc1.setAlpha(0)
            belly.setColorAt(1.0, bc1)
            p.setBrush(QBrush(belly))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(0, r * 0.25), r * 0.82, r * 0.65)

            # Glossy top-left glass specular highlight
            p.setBrush(QBrush(QColor(255, 255, 255, 78)))
            p.save()
            p.translate(-r * 0.34 - px_face * 0.2, -r * 0.46 - py_face * 0.2)
            p.rotate(-26)
            p.drawEllipse(QPointF(0, 0), r * 0.26, r * 0.13)
            p.restore()

            # --- Layer 4: Head Flame Crest ---
            self._draw_crest(p, r, px_back * 0.5, -r * 0.86 + py_back * 0.5, flame_col, glow_col)

            # --- Layer 5: Little Glossy Feet ---
            p.setBrush(QBrush(QColor(251, 146, 60)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(-r * 0.36, r * 0.86), r * 0.16, r * 0.11)
            p.drawEllipse(QPointF(r * 0.36, r * 0.86), r * 0.16, r * 0.11)

            # --- Layer 6: Live Cursor-Tracking Face (Eyes, Brows, Blush, Beak) ---
            if self._s["blush"] > 0.05:
                bl = QColor(251, 113, 133, int(self._s["blush"] * 120))
                p.setBrush(QBrush(bl))
                p.drawEllipse(QPointF(px_face - r * 0.48, py_face + r * 0.18), r * 0.16, r * 0.09)
                p.drawEllipse(QPointF(px_face + r * 0.48, py_face + r * 0.18), r * 0.16, r * 0.09)

            self._draw_eye(p, px_face - r * 0.34, py_face - r * 0.05, r * 0.24, eye_col, is_right=False)
            self._draw_eye(p, px_face + r * 0.34, py_face - r * 0.05, r * 0.24, eye_col, is_right=True)
            self._draw_beak(p, px_face, py_face + r * 0.16, r)

            # --- Layer 7: Sliding Headphones (Listening Mode) ---
            if self._s["headphones"] > 0.04:
                self._draw_headphones(p, r, self._s["headphones"])

            # --- Layer 8: Swinging Golden Notification Bell (Alert Mode) ---
            if self._s["bell"] > 0.04:
                self._draw_bell(p, r, self._s["bell"])

            p.restore()

            # --- Layer 9: Live Mood Particles ---
            for pt in self._particles:
                c = QColor(pt["color"])
                c.setAlpha(int(_clamp(pt["life"], 0.0, 1.0) * 235))
                if pt["kind"] == "zzz":
                    p.setPen(QPen(c))
                    p.setFont(QFont("Segoe UI", max(7, int(pt["r"] * 2.4)), QFont.Weight.Bold))
                    p.drawText(QPointF(pt["x"], pt["y"]), "z")
                elif pt["kind"] == "note":
                    p.setPen(QPen(c))
                    p.setFont(QFont("Segoe UI", max(8, int(pt["r"] * 2.7)), QFont.Weight.Bold))
                    p.drawText(QPointF(pt["x"], pt["y"]), "♪")
                elif pt["kind"] == "confetti":
                    p.setBrush(QBrush(c))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawRoundedRect(QRectF(pt["x"], pt["y"], pt["r"] * 1.4, pt["r"] * 0.9), 1.0, 1.0)
                else:
                    p.setBrush(QBrush(c))
                    p.setPen(Qt.PenStyle.NoPen)
                    self._draw_star(p, pt["x"], pt["y"], pt["r"])

        def _draw_wing(
            self,
            p: QPainter,
            x: float,
            y: float,
            r: float,
            angle_deg: float,
            is_left: bool,
            flame_col: QColor,
            glow_col: QColor,
        ) -> None:
            p.save()
            p.translate(x, y)
            p.rotate(angle_deg)
            sx = -1.0 if is_left else 1.0
            p.scale(sx, 1.0)

            grad = QLinearGradient(0, 0, r * 0.9, -r * 0.6)
            grad.setColorAt(0.0, flame_col)
            grad.setColorAt(1.0, glow_col.lighter(125))
            p.setBrush(QBrush(grad))
            p.setPen(QPen(QColor(255, 240, 200, 110), 0.7))

            path = QPainterPath()
            path.moveTo(0, 0)
            path.cubicTo(r * 0.35, -r * 0.55, r * 0.75, -r * 0.62, r * 0.85, -r * 0.28)
            path.cubicTo(r * 0.68, -r * 0.05, r * 0.82, r * 0.14, r * 0.56, r * 0.25)
            path.cubicTo(r * 0.38, r * 0.36, r * 0.15, r * 0.26, 0, r * 0.18)
            path.closeSubpath()
            p.drawPath(path)
            p.restore()

        def _draw_crest(self, p: QPainter, r: float, x: float, y: float, flame_col: QColor, glow_col: QColor) -> None:
            sway = math.sin(self._time * 5.0) * 3.5
            p.save()
            p.translate(x, y)
            p.rotate(sway)
            grad = QLinearGradient(0, r * 0.15, 0, -r * 0.55)
            grad.setColorAt(0.0, flame_col)
            grad.setColorAt(1.0, glow_col.lighter(135))
            p.setBrush(QBrush(grad))
            p.setPen(Qt.PenStyle.NoPen)
            path = QPainterPath()
            path.moveTo(-r * 0.22, r * 0.12)
            path.cubicTo(-r * 0.25, -r * 0.25, 0.0, -r * 0.45, r * 0.14, -r * 0.52)
            path.cubicTo(r * 0.12, -r * 0.2, r * 0.32, -r * 0.16, r * 0.22, r * 0.12)
            path.closeSubpath()
            p.drawPath(path)
            p.restore()

        def _draw_tail(self, p: QPainter, r: float, px: float, py: float, flame_col: QColor) -> None:
            sway = math.sin(self._time * 4.2 + 1.0) * 9.0
            p.save()
            p.translate(r * 0.52 + px, r * 0.62 + py)
            p.rotate(sway)
            p.setBrush(QBrush(flame_col))
            p.setPen(Qt.PenStyle.NoPen)
            path = QPainterPath()
            path.moveTo(0, 0)
            path.cubicTo(r * 0.45, r * 0.05, r * 0.65, r * 0.35, r * 0.42, r * 0.44)
            path.cubicTo(r * 0.22, r * 0.42, r * 0.08, r * 0.28, -r * 0.05, r * 0.14)
            path.closeSubpath()
            p.drawPath(path)
            p.restore()

        def _draw_eye(self, p: QPainter, x: float, y: float, er: float, eye_col: QColor, is_right: bool) -> None:
            wink = max(self._s["wink_r"], self._poke_wink) if is_right else 0.0
            openness = _clamp(self._s["eye_open"] * (1.0 - self._blink_val) * (1.0 - wink), 0.04, 1.3)
            happy = self._s["happy_curve"]

            # Laughing crescent or sleeping / winking arc
            if openness < 0.22 or happy > 0.72:
                pen = QPen(eye_col, max(2.2, er * 0.42), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                arc_h = er * (0.9 if happy > 0.5 else -0.55)
                path = QPainterPath()
                path.moveTo(x - er * 0.85, y + arc_h * 0.18)
                path.quadTo(x, y - arc_h, x + er * 0.85, y + arc_h * 0.18)
                p.drawPath(path)
                return

            # Outer glowing cyan iris halo
            h_rad = er * openness
            glow = QRadialGradient(QPointF(x, y), er * 1.45)
            gc = QColor(eye_col)
            gc.setAlpha(110)
            glow.setColorAt(0.0, gc)
            gc2 = QColor(eye_col)
            gc2.setAlpha(0)
            glow.setColorAt(1.0, gc2)
            p.setBrush(QBrush(glow))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(x, y), er * 1.45, h_rad * 1.45)

            # Main luminous cyan eye
            eye_grad = QRadialGradient(QPointF(x, y - h_rad * 0.2), er * 1.1)
            eye_grad.setColorAt(0.0, eye_col.lighter(135))
            eye_grad.setColorAt(0.7, eye_col)
            eye_grad.setColorAt(1.0, eye_col.darker(150))
            p.setBrush(QBrush(eye_grad))
            p.drawEllipse(QPointF(x, y), er, h_rad)

            # Cursor-tracking dark pupil inside eye
            gx = self._look_x * er * 0.34
            gy = self._look_y * h_rad * 0.30
            p.setBrush(QBrush(QColor(8, 28, 46, 215)))
            p.drawEllipse(QPointF(x + gx, y + gy), er * 0.46, h_rad * 0.46)

            # Specular catchlight (or starry highlight in working/celebrate)
            if self._s["starry"] > 0.4:
                p.setBrush(QBrush(QColor(255, 252, 210, int(self._s["starry"] * 245))))
                self._draw_star(p, x + gx + er * 0.08, y + gy - h_rad * 0.08, er * 0.42)
            else:
                p.setBrush(QBrush(QColor(255, 255, 255, 235)))
                p.drawEllipse(QPointF(x + gx - er * 0.24, y + gy - h_rad * 0.26), er * 0.22, h_rad * 0.22)

            # Expressive eyebrow
            brow_deg = self._s["brow_r"] if is_right else self._s["brow_l"]
            if abs(brow_deg) > 6.0:
                p.save()
                p.translate(x, y - h_rad * 1.25)
                p.rotate(brow_deg)
                p.setPen(QPen(eye_col.lighter(115), max(1.6, er * 0.26), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(-er * 0.65, 0), QPointF(er * 0.65, 0))
                p.restore()

        def _draw_beak(self, p: QPainter, x: float, y: float, r: float) -> None:
            bw = r * 0.22
            bh = r * 0.16
            # Upper beak
            p.setBrush(QBrush(QColor(251, 146, 60)))
            p.setPen(QPen(QColor(180, 83, 9, 160), 0.7))
            up = QPainterPath()
            up.moveTo(x - bw, y)
            up.quadTo(x, y - bh * 1.15, x + bw, y)
            up.quadTo(x, y + bh * 0.35, x - bw, y)
            p.drawPath(up)

            # Open happy mouth interior
            if self._s["beak_open"] > 0.12:
                oh = bh * (0.35 + self._s["beak_open"] * 0.95)
                p.setBrush(QBrush(QColor(190, 62, 54)))
                p.setPen(Qt.PenStyle.NoPen)
                low = QPainterPath()
                low.moveTo(x - bw * 0.72, y + bh * 0.08)
                low.quadTo(x, y + oh * 1.35, x + bw * 0.72, y + bh * 0.08)
                low.closeSubpath()
                p.drawPath(low)

        def _draw_headphones(self, p: QPainter, r: float, alpha: float) -> None:
            p.save()
            slide_y = -(1.0 - alpha) * r * 0.7
            p.translate(0, slide_y)
            c_band = QColor(56, 215, 248, int(alpha * 225))
            c_gold = QColor(250, 204, 21, int(alpha * 235))
            p.setPen(QPen(c_band, max(2.2, r * 0.13), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            arc = QRectF(-r * 1.02, -r * 1.02, r * 2.04, r * 2.04)
            p.drawArc(arc, 15 * 16, 150 * 16)
            p.setBrush(QBrush(c_band))
            p.setPen(QPen(c_gold, 1.2))
            p.drawRoundedRect(QRectF(-r * 1.16, -r * 0.25, r * 0.26, r * 0.52), r * 0.1, r * 0.1)
            p.drawRoundedRect(QRectF(r * 0.90, -r * 0.25, r * 0.26, r * 0.52), r * 0.1, r * 0.1)
            p.restore()

        def _draw_bell(self, p: QPainter, r: float, alpha: float) -> None:
            p.save()
            p.translate(r * 0.95, -r * 0.78)
            p.rotate(math.sin(self._time * 13.0) * 20.0)
            p.scale(alpha, alpha)
            p.setBrush(QBrush(QColor(250, 204, 21, int(alpha * 245))))
            p.setPen(QPen(QColor(180, 83, 9, int(alpha * 200)), 0.9))
            b = r * 0.34
            path = QPainterPath()
            path.moveTo(-b, b * 0.7)
            path.cubicTo(-b * 0.8, -b * 0.7, b * 0.8, -b * 0.7, b, b * 0.7)
            path.closeSubpath()
            p.drawPath(path)
            p.drawEllipse(QPointF(0, b * 0.85), b * 0.24, b * 0.24)
            p.restore()

        def _draw_star(self, p: QPainter, x: float, y: float, r: float) -> None:
            path = QPainterPath()
            path.moveTo(x, y - r)
            path.lineTo(x + r * 0.3, y - r * 0.3)
            path.lineTo(x + r, y)
            path.lineTo(x + r * 0.3, y + r * 0.3)
            path.lineTo(x, y + r)
            path.lineTo(x - r * 0.3, y + r * 0.3)
            path.lineTo(x - r, y)
            path.lineTo(x - r * 0.3, y - r * 0.3)
            path.closeSubpath()
            p.drawPath(path)
