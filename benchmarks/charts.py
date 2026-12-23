"""Small SVG charts, drawn from summary.json without a plotting library."""

from __future__ import annotations

import math
from html import escape

INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e4e4e4", "#ffffff"
SIZE_COLORS = ("#257de0", "#f47230", "#00b894")
BAR = "#257de0"


class Canvas:
    def __init__(self, width: int, height: int, title: str, note: str) -> None:
        self.width, self.height = width, height
        self.parts: list[str] = []
        self.text(16, 26, title, 16, INK, weight="600")
        self.text(16, 45, note, 12, MUTED)

    def text(self, x: float, y: float, value: str, size: int = 12, color: str = MUTED,
             anchor: str = "start", weight: str = "400") -> None:
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                          f'text-anchor="{anchor}" font-weight="{weight}">{escape(value)}</text>')

    def line(self, x1: float, y1: float, x2: float, y2: float, color: str = GRID,
             width: float = 1) -> None:
        self.parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                          f'stroke="{color}" stroke-width="{width}"/>')

    def path(self, points: list[tuple[float, float]], color: str) -> None:
        text = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        self.parts.append(f'<polyline points="{text}" fill="none" stroke="{color}" '
                          'stroke-width="2" stroke-linejoin="round"/>')

    def dot(self, x: float, y: float, color: str, tip: str) -> None:
        self.parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{color}" '
                          f'stroke="{SURFACE}" stroke-width="2"><title>{escape(tip)}</title>'
                          '</circle>')

    def bar(self, x: float, y: float, width: float, height: float, tip: str) -> None:
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(width, 1):.1f}" '
                          f'height="{height:.1f}" rx="3" fill="{BAR}"><title>{escape(tip)}'
                          '</title></rect>')

    def finish(self) -> str:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} '
                f'{self.height}" width="{self.width}" height="{self.height}" '
                'font-family="system-ui, sans-serif" role="img">'
                f'<rect width="100%" height="100%" fill="{SURFACE}"/>'
                + "".join(self.parts) + "</svg>")


# --- Chart 1: B against A by share of the graph, one panel per topology ----------------------
def crossover_chart(summary: dict) -> str:
    topologies = sorted({item["topology"] for item in summary["crossover"]})
    sizes = sorted({item["size"] for item in summary["crossover"]})
    points = [p for item in summary["crossover"] for p in item["points"]]
    columns, wide, tall = 4, 230, 190
    rows = math.ceil(len(topologies) / columns)
    canvas = Canvas(columns * wide + 40, rows * tall + 130,
                    "Incremental time divided by full recomputation time",
                    "Below the dark line, incremental is faster. Both axes are logarithmic. "
                    "Bars show 95 percent intervals over graphs.")
    low = math.floor(math.log10(min(p["low"] for p in points)))
    high = max(0.3, math.log10(max(p["high"] for p in points)))
    for place, size in enumerate(sizes):
        canvas.dot(24 + place * 130, 66, SIZE_COLORS[place], f"{size} records")
        canvas.text(34 + place * 130, 70, f"{size:,} records")
    for number, topology in enumerate(topologies):
        left = 60 + (number % columns) * wide
        top = 100 + (number // columns) * tall
        width, height = wide - 50, tall - 65

        def across(share: float) -> float:
            return left + (math.log10(share) + 4) / 4 * width

        def down(ratio: float) -> float:
            return top + (high - math.log10(ratio)) / (high - low) * height

        canvas.text(left, top - 6, topology, 12, INK, weight="600")
        for power in range(low, 1):
            canvas.line(left, down(10 ** power), left + width, down(10 ** power),
                        INK if power == 0 else GRID)
            canvas.text(left - 6, down(10 ** power) + 4, f"{10.0 ** power:g}", 10, anchor="end")
        for share, label in ((0.0001, "0.01%"), (0.01, "1%"), (1.0, "100%")):
            canvas.text(across(share), top + height + 16, label, 10, anchor="middle")
        for item in summary["crossover"]:
            if item["topology"] != topology:
                continue
            color = SIZE_COLORS[sizes.index(item["size"])]
            places = [(across(p["target"]), down(p["ratio"])) for p in item["points"]]
            for p, (x, _) in zip(item["points"], places):
                canvas.line(x, down(p["low"]), x, down(p["high"]), color)
            canvas.path(places, color)
            for p, (x, y) in zip(item["points"], places):
                canvas.dot(x, y, color, f"{item['size']:,} records, {p['target']:.2%}: "
                                        f"{p['ratio']:.3f} ({p['low']:.3f} to {p['high']:.3f})")
    canvas.text(canvas.width / 2, canvas.height - 10, "Share of the graph the edit touches",
                anchor="middle")
    return canvas.finish()


# --- Charts 2 to 4: plain horizontal bars ---------------------------------------------------------
def bars(title: str, note: str, rows: list[tuple[str, float, str, str]]) -> str:
    """Rows are (label, value, value label, tooltip)."""
    canvas = Canvas(760, 76 + 32 * len(rows), title, note)
    largest = max(value for _, value, _, _ in rows) or 1
    for number, (label, value, shown, tip) in enumerate(rows):
        y = 64 + number * 32
        canvas.text(226, y + 14, label, 12, INK, anchor="end")
        length = value / largest * 400
        canvas.bar(236, y, length, 20, tip)
        canvas.text(244 + length, y + 14, shown, 12, INK)
    return canvas.finish()


NAMES = {"A": "A full", "B": "B incremental", "C": "C threshold", "D": "D probe",
         "E": "E adaptive", "F": "F learned"}


def planner_chart(summary: dict) -> str:
    rows = []
    for key, name in NAMES.items():
        item = summary["comparison"]["fraction_workloads"][key]["time_vs_better_of_both"]
        rows.append((name, item["ratio"], f"{item['ratio']:.3f}",
                     f"{item['low']:.3f} to {item['high']:.3f}, {item['samples']} samples"))
    return bars("Time relative to the better of A and B on the same input",
                "Geometric mean over planned impact shares. 1.0 equals always picking the "
                "faster one.", rows)


def ablation_chart(summary: dict) -> str:
    rows = [(name, item["time_ratio"]["ratio"], f"{item['time_ratio']['ratio']:.2f}x",
             f"{item['time_ratio']['low']:.3f} to {item['time_ratio']['high']:.3f}")
            for name, item in summary["ablations"].items() if item["keeps_answers"]]
    return bars("Time after changing one thing",
                "Ratio to the strategy as normally run. Frozen heap: the garbage collector skips "
                "the loaded graph.", rows)


def meaning_chart(summary: dict) -> str:
    rows = [(name, item["correct"], f"{item['correct']} of {item['records']}",
             f"{item['missed_dependencies']} missed")
            for name, item in summary["semantics"]["methods"].items()]
    return bars("Records with the labeled status", "Independent labeled cases, current view.",
                rows)


def draw_all(summary: dict) -> dict[str, str]:
    return {"crossover": crossover_chart(summary), "planners": planner_chart(summary),
            "ablations": ablation_chart(summary), "meaning": meaning_chart(summary)}
