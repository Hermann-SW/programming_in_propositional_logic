"""ASCII renderer for 4.1.3 PLANARITY horvert representations."""

from __future__ import annotations

import re
from typing import Optional

from .inputs import Graph


def render_horvert(
    solution: dict[str, bool], graph: Optional[Graph] = None
) -> Optional[str]:
    """Render a horvert planar embedding from pos[v,i], grid[x,y], and optional ecol[e,x]."""
    level_to_vertex: dict[int, int] = {}
    vertex_to_level: dict[int, int] = {}
    grid: set[tuple[int, int]] = set()
    edge_cols: dict[tuple[int, int], list[int]] = {}

    max_x = 0
    max_y = 0

    for name, val in solution.items():
        if not val:
            continue
        m = re.fullmatch(r"pos\[(\d+),(\d+)\]", name)
        if m:
            v, lvl = int(m.group(1)), int(m.group(2))
            level_to_vertex[lvl] = v
            vertex_to_level[v] = lvl
            max_y = max(max_y, lvl)
            continue
        m = re.fullmatch(r"grid\[(\d+),(\d+)\]", name)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            grid.add((x, y))
            max_x = max(max_x, x)
            max_y = max(max_y, y)
            continue
        m = re.fullmatch(r"ecol\[\{(\d+),(\d+)\},(\d+)\]", name)
        if m:
            u, v, x = int(m.group(1)), int(m.group(2)), int(m.group(3))
            edge_cols.setdefault((u, v), []).append(x)
            max_x = max(max_x, x)
            continue

    if not level_to_vertex or not grid:
        return None

    # If ecol wasn't explicit (e.g. high-level planarity_highlevel.sat), infer one valid column per edge
    if not edge_cols and graph is not None:
        for e in graph.edges:
            if e.u in vertex_to_level and e.v in vertex_to_level:
                lo, hi = sorted((vertex_to_level[e.u], vertex_to_level[e.v]))
                for x in range(1, max_x + 1):
                    if (x, lo) in grid and (x, hi) in grid:
                        if all((x, k) not in grid for k in range(lo + 1, hi)):
                            edge_cols[(e.u, e.v)] = [x]
                            break

    # Build vertical edge occupancy on the 2D character canvas:
    # Level y sits at row `2 * (max_y - y)` (top = max_y, bottom = 1)
    # Gap between level y and y-1 sits at row `2 * (max_y - y) + 1`
    # Column x sits at col `3 * (x - 1)`
    vert_through_gap: set[tuple[int, int]] = set()  # (x, lower_level) meaning vertical edge between lower_level and lower_level+1
    vert_at_level: set[tuple[int, int]] = set()     # (x, level) where vertical edge passes strictly through (doesn't happen in valid horvert) or attaches
    edge_endpoints_at: dict[tuple[int, int], set[str]] = {}  # (x, y) -> {"up", "down"}

    for (u, v), cols in edge_cols.items():
        if u not in vertex_to_level or v not in vertex_to_level:
            continue
        lo, hi = sorted((vertex_to_level[u], vertex_to_level[v]))
        x = cols[0]  # draw primary column for this edge
        edge_endpoints_at.setdefault((x, lo), set()).add("up")
        edge_endpoints_at.setdefault((x, hi), set()).add("down")
        for y in range(lo, hi):
            vert_through_gap.add((x, y))
        for y in range(lo + 1, hi):
            vert_at_level.add((x, y))

    lines: list[str] = []
    # Compute consistent left prefix width across all levels
    prefixes: dict[int, str] = {}
    for y in range(max_y, 0, -1):
        v = level_to_vertex.get(y)
        v_lbl = f"v{v}" if v is not None else "?"
        if graph is not None and v in graph.node_labels:
            v_lbl = graph.node_labels[v]
        prefixes[y] = f"L{y} ({v_lbl:>2}): "
    pad = " " * max(len(p) for p in prefixes.values())

    # Header showing column numbers
    header = pad + "".join(f"{x:<3}" for x in range(1, max_x + 1))
    lines.append(header.rstrip())

    for y in range(max_y, 0, -1):
        prefix = prefixes[y].rjust(len(pad))

        # Row for level y
        row_chars: list[str] = []
        for x in range(1, max_x + 1):
            in_seg = (x, y) in grid
            in_right = (x + 1, y) in grid
            dirs = edge_endpoints_at.get((x, y), set())

            if in_seg:
                if dirs == {"up", "down"}:
                    ch = "┼"
                elif "up" in dirs:
                    ch = "┴"
                elif "down" in dirs:
                    ch = "┬"
                else:
                    ch = "━"
                conn = "━━" if in_right else "  "
            elif (x, y) in vert_at_level:
                ch = "│"
                conn = "  "
            else:
                ch = " "
                conn = "  "
            row_chars.append(ch + conn)

        lines.append((prefix + "".join(row_chars)).rstrip())

        # Gap row between level y and level y - 1
        if y > 1:
            gap_chars: list[str] = []
            for x in range(1, max_x + 1):
                if (x, y - 1) in vert_through_gap:
                    gap_chars.append("│  ")
                else:
                    gap_chars.append("   ")
            lines.append((pad + "".join(gap_chars)).rstrip())

    return "\n".join(lines)
