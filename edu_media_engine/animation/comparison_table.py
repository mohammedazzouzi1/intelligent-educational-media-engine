"""Procedural comparison table with staggered rows and directional reveals."""

from dataclasses import dataclass

from .reveals import eout, pop, reveal_clock, sm


@dataclass(frozen=True)
class ComparisonColumn:
    header: str
    accent: tuple[int, int, int]


@dataclass(frozen=True)
class ComparisonRow:
    criterion: str
    cells: tuple[str, ...]
    spans_table: bool = False


@dataclass(frozen=True)
class ComparisonTableConfig:
    title: str
    columns: tuple[ComparisonColumn, ...]
    rows: tuple[ComparisonRow, ...]
    duration_s: float = 5.4
    column_weights: tuple[float, ...] = ()
    rtl: bool = False


class ComparisonTableScene:
    def __init__(self, config):
        self.config = config
        if not config.columns or not config.rows or config.duration_s <= 0:
            raise ValueError("A comparison needs columns, rows, and a positive duration.")
        if any(len(row.cells) != (1 if row.spans_table else len(config.columns)) for row in config.rows):
            raise ValueError("Comparison row cells must match the columns.")
        self.weights = config.column_weights or (1.0,) * len(config.columns)
        if len(self.weights) != len(config.columns) or any(weight <= 0 for weight in self.weights):
            raise ValueError("Comparison column weights must be positive and match the columns.")

    def draw(self, theme, canvas, t, starts=None):
        cfg = self.config
        theme.chrome(canvas, t, cfg.title, cfg.duration_s, cfg.rtl)
        elapsed = reveal_clock(t, starts)
        left, right, gap = 110, 970, 12
        unit = (right - left - gap * (len(self.weights) - 1)) / sum(self.weights)
        edge = right if cfg.rtl else left
        positions = []
        headers = []
        for column, weight in zip(cfg.columns, self.weights):
            width = unit * weight
            center = edge + (-1 if cfg.rtl else 1) * width / 2
            edge += (-1 if cfg.rtl else 1) * (width + gap)
            positions.append((center, width))
            headers.append(canvas.measure(column.header, 44, width - 24, cfg.rtl)[1])
        header_height = max(headers) + 48
        for index, (column, (center, width)) in enumerate(zip(cfg.columns, positions)):
            alpha, shift = pop(elapsed(f"column-{index}", 0.36 + index * 0.14))
            top = 490 + shift
            canvas.box((center - width / 2, top, center + width / 2, top + header_height),
                       theme.background, alpha, radius=16)
            canvas.label(column.header, (center, top + header_height / 2), 44, width - 24,
                         column.accent, alpha, rtl=cfg.rtl)

        top = 530 + header_height
        row_layouts = []
        for row in cfg.rows:
            lanes = [(540, right - left)] if row.spans_table else positions
            label_h = canvas.measure(row.criterion, 37, right - left - 24, cfg.rtl)[1]
            cell_h = max(canvas.measure(cell, 55, width - 28, cfg.rtl)[1]
                         for cell, (_, width) in zip(row.cells, lanes))
            row_layouts.append((lanes, label_h, cell_h))
        padding = (1520 - top - sum(label + cell for _, label, cell in row_layouts)) / len(cfg.rows)
        if padding < 32:
            raise ValueError("Comparison table exceeds the safe frame area.")
        for index, (row, (lanes, label_h, cell_h)) in enumerate(zip(cfg.rows, row_layouts)):
            start = cfg.duration_s * (0.16 + index * 0.56 / max(1, len(cfg.rows) - 1))
            age = elapsed(f"row-{index}", start)
            alpha = sm(age / 0.45)
            focus = 1 - 0.55 * sm((age - 1.05) / 0.4)
            band_h = label_h + cell_h + padding * 0.62
            y = top + padding * 0.19
            canvas.box((left, y, right, y + band_h), theme.accent, 0.22 * alpha * focus, radius=20)
            canvas.label(row.criterion, (540, y + padding * 0.12 + label_h / 2), 37, 836,
                         theme.muted, alpha, rtl=cfg.rtl)
            for col, (cell, (cx, width)) in enumerate(zip(row.cells, lanes)):
                progress = elapsed(f"cell-{index}-{col}", start + 0.14 + col * 0.14) / 0.65
                canvas.label(cell, (cx, y + padding * 0.4 + label_h + cell_h / 2),
                             55, width - 28, theme.text, alpha, eout(progress), cfg.rtl)
            top += label_h + cell_h + padding
