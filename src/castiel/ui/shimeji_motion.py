"""Small deterministic Shimeji state machine, independent of Qt and Win32."""
from dataclasses import dataclass
import math
import random


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height


@dataclass(frozen=True)
class WindowEdge:
    handle: int
    rect: Rect
    screen: str


DEFAULT_ANCHORS = {
    "grab": (128, 20),
    "climb": (232, 128),
    "peek": (232, 128),
}


def physical_to_logical(rect: Rect, physical_screen: Rect, logical_screen: Rect) -> Rect:
    """Map relative to this monitor's origin, never divide global coordinates."""
    if min(physical_screen.width, physical_screen.height,
           logical_screen.width, logical_screen.height) <= 0:
        raise ValueError("Invalid monitor geometry")
    sx = logical_screen.width / physical_screen.width
    sy = logical_screen.height / physical_screen.height
    return Rect(
        logical_screen.x + (rect.x - physical_screen.x) * sx,
        logical_screen.y + (rect.y - physical_screen.y) * sy,
        rect.width * sx, rect.height * sy,
    )


class Motion:
    """Position is sprite top-left in Qt logical pixels, retained as floats."""
    WINDOW_STATES = {"approach", "climb", "peek", "window_stand", "sit"}
    FAST_STATES = {"walk", "approach", "climb", "fall", "land"}

    def __init__(self, x: float = 0, y: float = 0, size: int = 160,
                 anchors: dict | None = None, rng: random.Random | None = None):
        self.x, self.y, self.size = float(x), float(y), size
        self.anchors = {**DEFAULT_ANCHORS, **(anchors or {})}
        self.rng = rng or random.Random()
        self.state = "idle"
        self.facing = 1
        self.enabled = True
        self.windows_enabled = True
        self.paused = False
        self.sleeping = False
        self.thinking = False
        self.window: WindowEdge | None = None
        self.ignore_window: int | None = None
        self.vector = (1.0, 0.0)
        self.velocity = 0.0
        self.remaining = 0.0
        self._pause(initial=True)

    @property
    def render_state(self) -> str:
        return "walk" if self.state == "approach" else self.state

    @property
    def interval_ms(self) -> int:
        return 33 if self.state in self.FAST_STATES else 250 if self.state in self.WINDOW_STATES else 500

    def anchor(self, state: str | None = None, facing: int | None = None) -> tuple[float, float]:
        key = state or self.render_state
        ax, ay = self.anchors.get(key, (128, 232))
        direction = self.facing if facing is None else facing
        if key in {"climb", "peek", "walk"} and direction < 0:
            ax = 256 - ax
        return ax * self.size / 256, ay * self.size / 256

    def clamp(self, bounds: Rect) -> None:
        self.x = min(max(self.x, bounds.x), max(bounds.x, bounds.right - self.size))
        self.y = min(max(self.y, bounds.y), max(bounds.y, bounds.bottom - self.size))

    def set_position(self, x: float, y: float, bounds: Rect) -> None:
        self.x, self.y = x, y
        self.clamp(bounds)

    def _pause(self, initial: bool = False) -> None:
        self.remaining = self.rng.uniform(8, 20) if initial else self.rng.uniform(20, 55)

    def _idle(self, initial: bool = False) -> None:
        self.state = "idle"
        self.window = None
        self.velocity = 0.0
        self._pause(initial)

    def set_paused(self, paused: bool) -> None:
        if self.paused == paused:
            return
        self.paused = paused
        if not (self.sleeping or self.thinking or self.state == "grab"):
            self._idle(initial=True)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled and not (self.sleeping or self.thinking or self.state == "grab"):
            self._idle()
        elif self.enabled and self.state == "idle":
            self._pause(initial=True)

    def set_windows_enabled(self, enabled: bool) -> None:
        self.windows_enabled = bool(enabled)
        if not self.windows_enabled and self.window is not None:
            self._fall(ignore=True)

    def _priority(self) -> None:
        if self.sleeping:
            self.state = "sleep"
            self.window = None
        elif self.thinking:
            self.state = "thinking"
            self.window = None
        else:
            self._idle(initial=True)

    def set_sleeping(self, sleeping: bool) -> None:
        self.sleeping = bool(sleeping)
        self._priority()

    def set_thinking(self, thinking: bool) -> None:
        self.thinking = bool(thinking)
        self._priority()

    def begin_grab(self, cursor: tuple[float, float], bounds: Rect) -> None:
        if self.sleeping or self.thinking:
            return
        self.window = None
        self.state = "grab"
        self.drag(cursor, bounds)

    def drag(self, cursor: tuple[float, float], bounds: Rect) -> None:
        if self.state != "grab":
            return
        ax, ay = self.anchor()
        self.set_position(cursor[0] - ax, cursor[1] - ay, bounds)

    def release(self, bounds: Rect) -> None:
        if self.state == "grab":
            if self.enabled and not self.paused:
                self._fall()
            else:
                self._idle(initial=True)
            self.clamp(bounds)

    def _fall(self, ignore: bool = False) -> None:
        if ignore and self.window is not None:
            self.ignore_window = self.window.handle
        self.window = None
        self.state = "fall"
        self.velocity = 0.0

    def _walk(self) -> None:
        angle = self.rng.randrange(8) * math.pi / 4
        self.vector = math.cos(angle), math.sin(angle)
        if abs(self.vector[0]) > 0.01:
            self.facing = 1 if self.vector[0] > 0 else -1
        self.state = "walk"
        self.remaining = self.rng.uniform(2, 5)

    def _window_usable(self, window: WindowEdge, bounds: Rect) -> bool:
        r = window.rect
        _, ground = self.anchor("window_stand")
        return (
            r.width >= self.size * 0.7 and r.height >= self.size * 0.7
            and r.y - ground >= bounds.y
            and r.y + self.size - ground <= bounds.bottom
            and r.right > bounds.x + self.size / 2
            and r.x < bounds.right - self.size / 2
        )

    def _edge_target(self, window: WindowEdge, bounds: Rect, facing: int) -> tuple[float, float] | None:
        if not self._window_usable(window, bounds):
            return None
        ax, ay = self.anchor("climb", facing)
        r = window.rect
        x = (r.x if facing > 0 else r.right) - ax
        min_y = max(bounds.y, r.y + self.size * 0.1 - ay)
        max_y = min(bounds.bottom - self.size, r.bottom - ay)
        if x < bounds.x or x + self.size > bounds.right or min_y > max_y:
            return None
        return x, min(max(self.y, min_y), max_y)

    def start_window(self, window: WindowEdge, bounds: Rect) -> bool:
        if not (self.enabled and self.windows_enabled) or self.paused or self.sleeping or self.thinking:
            return False
        candidates = [
            (facing, point) for facing in (1, -1)
            if (point := self._edge_target(window, bounds, facing)) is not None
        ]
        if not candidates:
            return False
        self.facing, _ = min(candidates, key=lambda pair: math.dist((self.x, self.y), pair[1]))
        self.window = window
        self.state = "approach"
        self.remaining = 12.0  # abandon a distant edge, rather than follow forever
        return True

    def _refresh_window(self, current: WindowEdge | None, bounds: Rect) -> bool:
        if self.window is None:
            return True
        if (current is None or current.handle != self.window.handle
                or current.screen != self.window.screen or not self._window_usable(current, bounds)):
            self._fall(ignore=True)
            return False
        if self.state != "approach":
            self.x += current.rect.x - self.window.rect.x
            self.y += current.rect.y - self.window.rect.y
        self.window = current
        self.clamp(bounds)
        if self.state in {"climb", "peek"}:
            ax, _ = self.anchor()
            edge_x = current.rect.x if self.facing > 0 else current.rect.right
            if abs(self.x + ax - edge_x) > 2:
                self._fall(ignore=True)
                return False
        elif self.state in {"land", "window_stand", "sit"}:
            ax, ay = self.anchor()
            if (abs(self.y + ay - current.rect.y) > 2
                    or not current.rect.x <= self.x + ax <= current.rect.right):
                self._fall(ignore=True)
                return False
        return True

    def _stand_on(self, window: WindowEdge, bounds: Rect, state: str = "window_stand") -> bool:
        if not self._window_usable(window, bounds):
            return False
        ax, ay = self.anchor(state)
        if window.rect.y - ay < bounds.y or window.rect.y - ay + self.size > bounds.bottom:
            return False
        left = max(bounds.x + ax, window.rect.x + self.size * 0.15)
        right = min(bounds.right - self.size + ax, window.rect.right - self.size * 0.15)
        if left > right:
            return False
        self.x = min(max(self.x + ax, left), right) - ax
        self.y = window.rect.y - ay
        self.state = state
        self.window = window
        self.remaining = 0.22 if state == "land" else self.rng.uniform(1, 2)
        return True

    def tick(self, elapsed: float, bounds: Rect, foreground: WindowEdge | None = None) -> None:
        dt = max(0.0, min(elapsed, 2.0))
        motion_dt = min(dt, 0.1)
        self.clamp(bounds)
        if self.sleeping or self.thinking or self.paused or self.state == "grab":
            return
        if self.window is not None and not self._refresh_window(foreground, bounds):
            return
        if not self.enabled:
            if self.state != "idle":
                self._idle()
            return
        if self.state == "idle":
            self.remaining -= dt
            if self.remaining <= 0:
                choice = self.rng.random()
                if choice < 0.35 and foreground is not None and self.start_window(foreground, bounds):
                    return
                if choice > 0.8:
                    self.state = "reading"
                    self.remaining = self.rng.uniform(3, 7)
                else:
                    self._walk()
            return
        if self.state == "reading":
            self.remaining -= dt
            if self.remaining <= 0:
                self._idle()
            return
        if self.state == "walk":
            self.remaining -= dt
            dx, dy = self.vector
            nx = self.x + dx * 90 * motion_dt
            ny = self.y + dy * 90 * motion_dt
            if nx < bounds.x or nx > bounds.right - self.size:
                dx = -dx
            if ny < bounds.y or ny > bounds.bottom - self.size:
                dy = -dy
            self.vector = dx, dy
            if abs(dx) > 0.01:
                self.facing = 1 if dx > 0 else -1
            self.set_position(nx, ny, bounds)
            if self.remaining <= 0:
                self._idle()
            return
        if self.state == "approach" and self.window:
            target = self._edge_target(self.window, bounds, self.facing)
            self.remaining -= dt
            if target is None or self.remaining <= 0:
                self._idle()
                return
            dx, dy = target[0] - self.x, target[1] - self.y
            distance = math.hypot(dx, dy)
            step = 110 * motion_dt
            if distance <= step + 0.01:
                self.x, self.y = target
                self.state = "climb"
            elif step > 0:
                self.x += dx / distance * step
                self.y += dy / distance * step
            return
        if self.state == "climb" and self.window:
            ax, ay = self.anchor("climb")
            edge_x = self.window.rect.x if self.facing > 0 else self.window.rect.right
            target_y = max(bounds.y, self.window.rect.y + self.size * 0.1 - ay)
            self.x = edge_x - ax
            self.y = max(target_y, self.y - 85 * motion_dt)
            if self.y <= target_y + 0.1:
                pax, pay = self.anchor("peek")
                self.x = edge_x - pax
                self.y = max(bounds.y, self.window.rect.y + self.size * 0.1 - pay)
                self.state = "peek"
                self.remaining = 1.4
            self.clamp(bounds)
            return
        if self.state in {"peek", "window_stand", "sit", "land"}:
            self.remaining -= dt
            if self.remaining > 0:
                return
            if self.state == "peek" and self.window:
                if not self._stand_on(self.window, bounds):
                    self._fall(ignore=True)
            elif self.state == "window_stand" and self.window:
                # The designer's sitting anchor is at the seat, not the feet.
                # Preserve the physical point on the top edge when pose changes.
                old_ax, old_ay = self.anchor("window_stand")
                ax, ay = self.anchor("sit")
                target_x = self.x + old_ax - ax
                target_y = self.y + old_ay - ay
                if (bounds.x <= target_x <= bounds.right - self.size
                        and bounds.y <= target_y <= bounds.bottom - self.size):
                    self.x, self.y = target_x, target_y
                    self.state = "sit"
                    self.remaining = self.rng.uniform(3, 7)
                else:
                    self._fall(ignore=True)
            elif self.state == "sit":
                self._fall(ignore=True)
            elif self.state == "land" and self.window:
                self.state = "window_stand"
                self.remaining = 1.5
            else:
                self._idle()
            return
        if self.state == "fall":
            old_y = self.y
            self.velocity = min(520.0, self.velocity + 720.0 * motion_dt)
            self.y += self.velocity * motion_dt
            ax, ay = self.anchor("fall")
            if (self.windows_enabled and foreground is not None
                    and foreground.handle != self.ignore_window
                    and self._window_usable(foreground, bounds)
                    and old_y + ay <= foreground.rect.y <= self.y + ay
                    and foreground.rect.x <= self.x + ax <= foreground.rect.right):
                if self._stand_on(foreground, bounds, "land"):
                    self.velocity = 0.0
                    self.ignore_window = None
                    return
            if self.y >= bounds.bottom - self.size:
                self.y = max(bounds.y, bounds.bottom - self.size)
                self.state = "land"
                self.remaining = 0.22
                self.velocity = 0.0
                self.ignore_window = None
            self.clamp(bounds)
