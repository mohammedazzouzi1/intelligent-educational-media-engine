"""Horizontal timeline with a progressive spine and moving milestone focus."""

from dataclasses import dataclass

from .reveals import clamp, eout, pop, reveal_clock


@dataclass(frozen=True)
class TimelineEvent:
    year_label: str
    title: str
    subtitle: str = ""
    accent: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class TimelineConfig:
    title: str
    events: tuple[TimelineEvent, ...]
    duration_s: float = 5.4
    rtl: bool = False


class HorizontalTimelineScene:
    def __init__(self, config):
        if not 1 <= len(config.events) <= 4 or config.duration_s <= 0:
            raise ValueError("A timeline needs one to four milestones and a positive duration.")
        self.config = config

    def draw(self, theme, canvas, t, starts=None):
        cfg = self.config
        theme.chrome(canvas, t, cfg.title, cfg.duration_s, cfg.rtl)
        elapsed = reveal_clock(t, starts)
        count = len(cfg.events)
        spacing = 840 / count
        spine_y = 720
        tip = 120 + 840 * eout(elapsed("spine", 0.3) / 1.4)
        span = (1080 - tip, 960) if cfg.rtl else (120, tip)
        canvas.box((span[0], spine_y - 3, span[1], spine_y + 3), theme.accent)
        spotlight = clamp((t - 0.65) / max(cfg.duration_s - 1.2, 0.1)) * (count - 1)
        for index, event in enumerate(cfg.events):
            x = 120 + spacing * (index + 0.5)
            if cfg.rtl:
                x = 1080 - x
            start = cfg.duration_s * (0.1 + 0.56 * index / max(count - 1, 1))
            age = elapsed(f"year-{index}", start)
            alpha, shift = pop(age)
            focus = clamp(1 - abs(spotlight - index) * 0.85)
            accent = event.accent or theme.accent
            canvas.circle(x, spine_y, 25 + 10 * focus, accent, 0.28 * alpha)
            canvas.circle(x, spine_y, 13, accent, alpha)
            canvas.label(event.year_label, (x, 640 + shift), 42, spacing - 12, accent, alpha, rtl=cfg.rtl)
            top = 815 + shift
            stem = eout((age - 0.12) / 0.45)
            canvas.box((x - 2, 742, x + 2, 742 + (top - 742) * stem), accent, alpha)
            width = spacing - 16
            canvas.box((x - width / 2, top, x + width / 2, top + 535),
                       theme.background, alpha * (0.76 + 0.24 * focus), radius=22)
            title_h = canvas.measure(event.title, 39, width - 24, cfg.rtl)[1]
            sub_h = canvas.measure(event.subtitle, 32, width - 24, cfg.rtl)[1]
            if title_h + sub_h > 430:
                raise ValueError("Timeline milestone text exceeds the card height.")
            canvas.label(event.title, (x, top + 38 + title_h / 2), 39, width - 24,
                         theme.text, alpha, rtl=cfg.rtl)
            canvas.label(event.subtitle, (x, top + 65 + title_h + sub_h / 2), 32, width - 24,
                         theme.muted, alpha, rtl=cfg.rtl)
