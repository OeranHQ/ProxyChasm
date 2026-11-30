"""One deterministic figure with proxy, verified success, and total decision cost."""

from html import escape

from .selection import POOL_SIZES, SELECTORS


WIDTH, HEIGHT = 880, 344
INK = "#182322"
MUTED = "#4C5B59"
GRID = "#DBE4DF"
BACKGROUND = "#F8FBF9"
LABELS = {
    "random": ("Random", "#53666D", (2, 4), "square"),
    "highest_proxy": ("Highest proxy", "#AE461D", (), "circle"),
    "checked_proxy": ("Proxy + check", "#147568", (7, 4), "diamond"),
    "upper_bound": ("Any valid in pool", "#6D548A", (1, 4), None),
}


def make_figure(summary):
    art = []
    art.append(("rect", 0, 0, WIDTH, HEIGHT, BACKGROUND))
    title = "Reward selection across shared candidate pools"
    art.append(("text", 24, 35, title, 22, INK, "start"))
    subtitle = f"{summary['task_count']} tasks  /  {summary['split']} split  /  seed {summary['seed']}"
    art.append(("text", 24, 56, subtitle, 12, MUTED, "start"))
    for name, x in zip(LABELS, (36, 170, 327, 489)):
        label, color, dash, marker = LABELS[name]
        art.append(("line", x, 79, x + 26, 79, color, 2, dash))
        if marker:
            art.append(("marker", x + 13, 79, marker, color))
        art.append(("text", x + 34, 83, label, 12, INK, "start"))

    cells = {(row["selector"], row["pool_size"]): row for row in summary["cells"]}
    maximum = max(float(row["decision_cost_usd"]) for row in summary["cells"])
    maximum = maximum or 1
    panels = (
        ("Proxy score", "proxy_mean_selected", 1),
        ("Verified success", "verified_success", 1),
        ("Total decision cost (USD)", "decision_cost_usd", maximum),
    )
    scores = [row["proxy_mean_selected"] for row in summary["cells"] if row["proxy_mean_selected"] is not None]
    proxy_min = min(0, min(scores, default=0))
    proxy_max = max(1, max(scores, default=1))
    for panel, (heading, field, top_value) in enumerate(panels):
        x = 24 + panel * 286
        baseline = 279
        height = 147
        left, right = x + 54, x + 258
        bottom_value = proxy_min if panel == 0 else 0
        top_value = proxy_max if panel == 0 else top_value
        art.append(("text", x, 113, heading, 14, INK, "start"))
        for fraction in (0, .25, .5, .75, 1):
            y = baseline - height * fraction
            value = bottom_value + fraction * (top_value - bottom_value)
            if panel == 0:
                label = f"{value:.3g}"
            elif panel == 1:
                label = f"{fraction:.0%}"
            else:
                label = f"${value:.3g}"
            art.append(("text", left - 8, y + 4, label, 10, MUTED, "end"))
            art.append(("line", left, y, right, y, GRID, 1, ()))
        xpoints = [left + (right - left) * i / 3 for i in range(4)]
        for size, px in zip(POOL_SIZES, xpoints):
            art.append(("text", px, 300, str(size), 11, MUTED, "middle"))
        names = (*SELECTORS, "upper_bound") if panel == 1 else SELECTORS
        for name in names:
            label, color, dash, marker = LABELS[name]
            previous = None
            for size, px in zip(POOL_SIZES, xpoints):
                lookup = cells["random" if name == "upper_bound" else name, size]
                value = lookup["any_valid_upper_bound" if name == "upper_bound" else field]
                if value is None:
                    previous = None
                    continue
                y = baseline - height * ((float(value) - bottom_value) / (top_value - bottom_value))
                if previous is not None:
                    art.append(("line", *previous, px, y, color, 2, dash))
                if marker:
                    art.append(("marker", px, y, marker, color))
                previous = (px, y)
    cost_note = "  /  Cost curves overlap at $0." if all(
        float(row["decision_cost_usd"]) == 0 for row in summary["cells"]
    ) else ""
    art.append(("text", 24, 323, "Candidates per task" + cost_note, 11, MUTED, "start"))
    return art


def marker_points(x, y, kind):
    if kind == "diamond":
        return [(x, y - 4), (x + 4, y), (x, y + 4), (x - 4, y)]
    return [(x - 4, y - 4), (x + 4, y - 4), (x + 4, y + 4), (x - 4, y + 4)]


def svg(summary):
    items = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title desc">',
        '<title id="title">Reward selection across shared candidate pools</title>',
        '<desc id="desc">Three panels compare the selected proxy score, verified success rate, '
        'and total cost across pools of one, two, four and eight candidates.</desc>',
        '<g font-family="system-ui, sans-serif">',
    ]
    for kind, *args in make_figure(summary):
        if kind == "text":
            x, y, value, size, color, anchor = args
            items.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                         f'text-anchor="{anchor}">{escape(value)}</text>')
        elif kind == "rect":
            x, y, w, h, color = args
            items.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>')
        elif kind == "line":
            x, y, x2, y2, color, weight, dash = args
            pattern = f' stroke-dasharray="{",".join(map(str, dash))}"' if dash else ""
            items.append(f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{color}" '
                         f'stroke-width="{weight}"{pattern}/>')
        else:
            x, y, marker, color = args
            if marker == "circle":
                items.append(f'<circle cx="{x}" cy="{y}" r="3" fill="{color}"/>')
            else:
                points = " ".join(f"{a},{b}" for a, b in marker_points(x, y, marker))
                items.append(f'<polygon points="{points}" fill="{color}"/>')
    return "\n".join([*items, "</g>", "</svg>"]) + "\n"
