"""Render a before/after figure directly from the campus simulation."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmark import BUDGET
from backend.engine import simulate
from backend.examples import get_example
from backend.optimizer import optimize


def panel(x, label, result, stations):
    ratio = result["stats"]["coverageRatio"]
    grid = result["grid"]
    assert grid["stepM"] == 5 and (grid["columns"], grid["rows"]) == (80, 60)
    yield f'<g transform="translate({x},0)">'
    yield f'<text x="0" y="43" font-size="20" font-weight="600">{label}</text>'
    yield f'<text x="400" y="43" text-anchor="end" font-size="28" font-weight="700">{ratio:.2%}</text>'
    yield '<g transform="translate(0,62)">'
    yield '<rect width="400" height="300" fill="#dce6ef"/>'
    for color, condition in [("#087e81", lambda p: p["valid"] and p["covered"]),
                             ("#33445e", lambda p: not p["valid"])]:
        cells = "".join(f'M{p["xM"]-2.5:.0f} {297.5-p["yM"]:.0f}h5v5h-5z'
                        for p in result["points"] if condition(p))
        yield f'<path d="{cells}" fill="{color}" shape-rendering="crispEdges"/>'
    for station in stations:
        yield (f'<circle cx="{station["x"]}" cy="{300-station["y"]}" r="6" '
               'fill="#ffbb41" stroke="#17253d" stroke-width="2"/>')
    yield '</g></g>'


def main():
    project = get_example("campus")
    baseline = simulate(project)
    optimized = optimize(project, BUDGET.copy())
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="888" height="424" viewBox="0 0 888 424">',
           '<title>Simulated coverage on the campus grid, 400 m by 300 m</title>',
           '<rect width="888" height="424" fill="#f7fafc" rx="12"/>',
           '<g font-family="Arial, sans-serif" fill="#17253d">']
    out.extend(panel(30, "Initial placement", baseline, project["scene"]["stations"]))
    out.extend(panel(458, "Optimized placement", optimized["result"], optimized["stations"]))
    labels = [(30, "#087e81", "Covered"), (225, "#dce6ef", "Below threshold"),
              (479, "#33445e", "Building mask"), (710, "#ffbb41", "Base station")]
    for x, color, label in labels:
        out.append(f'<circle cx="{x+7}" cy="394" r="7" fill="{color}"/>')
        out.append(f'<text x="{x+24}" y="400" font-size="17">{label}</text>')
    out.append('</g></svg>')
    (ROOT / "docs" / "campus.svg").write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
