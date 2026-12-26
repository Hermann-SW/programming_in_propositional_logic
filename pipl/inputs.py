"""Input loaders for LEDA graphs, simple edge lists, DIMACS graphs, DOT, and JSON instances."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass(frozen=True, order=True)
class Edge:
    """Undirected edge {u, v} canonicalized with u <= v."""
    u: int
    v: int

    def __init__(self, u: int, v: int):
        a, b = (u, v) if u <= v else (v, u)
        object.__setattr__(self, "u", a)
        object.__setattr__(self, "v", b)

    def __contains__(self, item: Any) -> bool:
        return item == self.u or item == self.v

    def __iter__(self):
        yield self.u
        yield self.v

    def __str__(self) -> str:
        return f"{{{self.u},{self.v}}}"

    def __repr__(self) -> str:
        return f"Edge({self.u}, {self.v})"


@dataclass(frozen=True, order=True)
class Arc:
    """Directed arc (u, v)."""
    u: int
    v: int

    def __iter__(self):
        yield self.u
        yield self.v

    def __str__(self) -> str:
        return f"({self.u},{self.v})"

    def __repr__(self) -> str:
        return f"Arc({self.u}, {self.v})"


@dataclass
class Graph:
    num_vertices: int
    directed: bool = False
    edges: list[Edge] = field(default_factory=list)
    arcs: list[Arc] = field(default_factory=list)
    node_labels: dict[int, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.vertices: list[int] = list(range(1, self.num_vertices + 1))
        self._neighbors: dict[int, list[int]] = {v: [] for v in self.vertices}
        self._in_neighbors: dict[int, list[int]] = {v: [] for v in self.vertices}
        self._out_neighbors: dict[int, list[int]] = {v: [] for v in self.vertices}
        self._incident: dict[int, list[Edge]] = {v: [] for v in self.vertices}

        # Deduplicate while preserving order
        seen_e: set[Edge] = set()
        unique_e: list[Edge] = []
        for e in self.edges:
            if e not in seen_e:
                seen_e.add(e)
                unique_e.append(e)
        self.edges = unique_e

        seen_a: set[Arc] = set()
        unique_a: list[Arc] = []
        for a in self.arcs:
            if a not in seen_a:
                seen_a.add(a)
                unique_a.append(a)
        self.arcs = unique_a

        if self.directed:
            if not self.edges and self.arcs:
                for a in self.arcs:
                    e = Edge(a.u, a.v)
                    if e not in seen_e:
                        seen_e.add(e)
                        self.edges.append(e)
            for a in self.arcs:
                self._out_neighbors[a.u].append(a.v)
                self._in_neighbors[a.v].append(a.u)
                if a.v not in self._neighbors[a.u]:
                    self._neighbors[a.u].append(a.v)
                if a.u not in self._neighbors[a.v]:
                    self._neighbors[a.v].append(a.u)
        else:
            for e in self.edges:
                self._neighbors[e.u].append(e.v)
                if e.u != e.v:
                    self._neighbors[e.v].append(e.u)
                self._incident[e.u].append(e)
                if e.u != e.v:
                    self._incident[e.v].append(e)
                if not self.arcs:
                    self._out_neighbors[e.u].append(e.v)
                    self._in_neighbors[e.v].append(e.u)
                    if e.u != e.v:
                        self._out_neighbors[e.v].append(e.u)
                        self._in_neighbors[e.u].append(e.v)

        for v in self.vertices:
            self._neighbors[v].sort()
            self._in_neighbors[v].sort()
            self._out_neighbors[v].sort()

        if self.directed:
            for e in self.edges:
                self._incident[e.u].append(e)
                if e.u != e.v:
                    self._incident[e.v].append(e)

    def neighbors(self, v: int) -> list[int]:
        return list(self._neighbors.get(v, []))

    def in_neighbors(self, v: int) -> list[int]:
        return list(self._in_neighbors.get(v, []))

    def out_neighbors(self, v: int) -> list[int]:
        return list(self._out_neighbors.get(v, []))

    def incident_edges(self, v: int) -> list[Edge]:
        return list(self._incident.get(v, []))

    def adjacent_edges(self, e: Edge) -> list[Edge]:
        result: list[Edge] = []
        seen: set[Edge] = {e}
        for v in (e.u, e.v):
            for f in self._incident.get(v, []):
                if f not in seen:
                    seen.add(f)
                    result.append(f)
        return result

    def triangles(self) -> list[tuple[Edge, Edge, Edge]]:
        edge_set = set(self.edges)
        tris: list[tuple[Edge, Edge, Edge]] = []
        for u in self.vertices:
            for v in self._neighbors[u]:
                if v <= u:
                    continue
                for w in self._neighbors[v]:
                    if w <= v:
                        continue
                    if Edge(u, w) in edge_set:
                        tris.append((Edge(u, v), Edge(v, w), Edge(u, w)))
        return tris

    def simple_cycles(self, max_len: int) -> list[tuple[Edge, ...]]:
        """Enumerate all simple undirected cycles of length 3..max_len as tuples of Edges."""
        if max_len < 3:
            return []
        cycles: list[tuple[Edge, ...]] = []
        for start in self.vertices:
            # DFS finding cycles whose minimum vertex is `start`
            # Require second vertex < last vertex to avoid counting each cycle twice (reverse orientation)
            stack: list[tuple[int, list[int]]] = [(start, [start])]
            while stack:
                curr, path = stack.pop()
                for nxt in self._neighbors[curr]:
                    if nxt == start and len(path) >= 3:
                        if path[1] < path[-1]:
                            cyc_edges = tuple(
                                Edge(path[i], path[(i + 1) % len(path)])
                                for i in range(len(path))
                            )
                            cycles.append(cyc_edges)
                    elif nxt > start and nxt not in path and len(path) < max_len:
                        stack.append((nxt, path + [nxt]))
        return cycles


@dataclass
class InstanceData:
    """Container for problem instance data passed to a .sat program."""
    graph: Optional[Graph] = None
    params: dict[str, Any] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)


def _strip_leda_delims(s: str) -> str:
    s = s.strip()
    if s.startswith("|{") and s.endswith("}|"):
        return s[2:-2]
    if s.startswith("|") and s.endswith("|") and len(s) >= 2:
        return s[1:-1]
    return s


def parse_leda_graph(text: str) -> Graph:
    """Parse a LEDA graph format (.gw / .leda) file."""
    raw_lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in raw_lines if line and not line.startswith("#")]

    if not lines or not lines[0].startswith("LEDA.GRAPH"):
        raise ValueError("Not a valid LEDA.GRAPH file (missing 'LEDA.GRAPH' header)")

    idx = 1
    if idx + 2 >= len(lines):
        raise ValueError("Truncated LEDA.GRAPH header")
    _node_type = lines[idx]
    _edge_type = lines[idx + 1]
    idx += 2

    # Optional direction indicator: -1 = directed, -2 = undirected
    directed = False
    if idx < len(lines) and lines[idx] in ("-1", "-2"):
        directed = lines[idx] == "-1"
        idx += 1

    if idx >= len(lines):
        raise ValueError("Missing node count in LEDA.GRAPH")
    num_nodes = int(lines[idx])
    idx += 1

    node_labels: dict[int, str] = {}
    for v in range(1, num_nodes + 1):
        if idx >= len(lines):
            raise ValueError(f"Expected {num_nodes} node lines in LEDA.GRAPH, ran out at {v}")
        lbl = _strip_leda_delims(lines[idx])
        if lbl:
            node_labels[v] = lbl
        idx += 1

    if idx >= len(lines):
        raise ValueError("Missing edge count in LEDA.GRAPH")
    num_edges = int(lines[idx])
    idx += 1

    edges: list[Edge] = []
    arcs: list[Arc] = []
    for k in range(num_edges):
        if idx >= len(lines):
            raise ValueError(f"Expected {num_edges} edge lines in LEDA.GRAPH, ran out at {k}")
        parts = lines[idx].split()
        if len(parts) < 2:
            raise ValueError(f"Invalid LEDA edge line: {lines[idx]!r}")
        u, v = int(parts[0]), int(parts[1])
        if directed:
            arcs.append(Arc(u, v))
        else:
            edges.append(Edge(u, v))
        idx += 1

    return Graph(
        num_vertices=num_nodes,
        directed=directed,
        edges=edges,
        arcs=arcs,
        node_labels=node_labels,
    )


def parse_edge_list(text: str) -> InstanceData:
    """Parse a simple edge-list / DIMACS graph file (.graph, .edgelist, .txt)."""
    directed = False
    declared_n: Optional[int] = None
    params: dict[str, Any] = {}
    raw_edges: list[tuple[str, str]] = []
    vertex_tokens: list[str] = []

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        lower = line.lower()
        if lower == "directed":
            directed = True
            continue
        if lower == "undirected":
            directed = False
            continue
        if lower.startswith("c "):
            # DIMACS comment
            continue
        if lower.startswith("p "):
            parts = line.split()
            if len(parts) >= 3:
                declared_n = int(parts[2])
            continue
        if lower.startswith("vertices ") or lower.startswith("nodes "):
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                declared_n = int(parts[1])
            else:
                vertex_tokens.extend(parts[1:])
            continue
        if lower.startswith("param "):
            m = re.match(r"param\s+([A-Za-z_]\w*)\s*=\s*(.+)", line, re.IGNORECASE)
            if m:
                k, val_s = m.group(1), m.group(2).strip()
                params[k] = int(val_s) if re.fullmatch(r"-?\d+", val_s) else val_s
            continue

        parts = line.split()
        if parts[0].lower() == "e" and len(parts) >= 3:
            raw_edges.append((parts[1], parts[2]))
        elif len(parts) >= 2:
            raw_edges.append((parts[0], parts[1]))
        else:
            raise ValueError(f"Invalid line {lineno} in graph file: {raw!r}")

    # Determine if all vertices are positive integers
    all_tokens = list(vertex_tokens) + [t for uv in raw_edges for t in uv]
    all_int = all(re.fullmatch(r"\d+", t) for t in all_tokens) if all_tokens else True

    node_labels: dict[int, str] = {}
    if all_int:
        ints = [int(t) for t in all_tokens]
        has_zero = any(x == 0 for x in ints)
        offset = 1 if has_zero else 0
        max_v = max((x + offset for x in ints), default=0)
        num_v = max(declared_n or 0, max_v)
        mapped_pairs = [(int(u) + offset, int(v) + offset) for u, v in raw_edges]
        if has_zero:
            for v in range(1, num_v + 1):
                node_labels[v] = str(v - 1)
    else:
        name_to_id: dict[str, int] = {}
        for tok in all_tokens:
            if tok not in name_to_id:
                vid = len(name_to_id) + 1
                name_to_id[tok] = vid
                node_labels[vid] = tok
        num_v = max(declared_n or 0, len(name_to_id))
        mapped_pairs = [(name_to_id[u], name_to_id[v]) for u, v in raw_edges]

    if directed:
        g = Graph(
            num_vertices=num_v,
            directed=True,
            arcs=[Arc(u, v) for u, v in mapped_pairs],
            node_labels=node_labels,
        )
    else:
        g = Graph(
            num_vertices=num_v,
            directed=False,
            edges=[Edge(u, v) for u, v in mapped_pairs],
            node_labels=node_labels,
        )
    return InstanceData(graph=g, params=params)


def parse_dot_graph(text: str) -> Graph:
    """Parse a simple Graphviz DOT (.dot / .gv) graph."""
    # Remove C/C++ and # comments
    cleaned = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"//[^\n]*", "", cleaned)
    cleaned = re.sub(r"#[^\n]*", "", cleaned)

    directed = bool(re.search(r"\bdigraph\b", cleaned))
    # Extract body inside outermost { ... }
    m = re.search(r"\{(.*)\}", cleaned, flags=re.DOTALL)
    body = m.group(1) if m else cleaned
    # Remove attribute brackets [...]
    body = re.sub(r"\[[^\]]*\]", "", body)

    edge_op = "->" if directed else "--"
    raw_edges: list[tuple[str, str]] = []
    isolated_nodes: list[str] = []

    for stmt in re.split(r"[;\n]+", body):
        stmt = stmt.strip()
        if not stmt:
            continue
        # Skip graph/node/edge default attribute statements or assignments
        if re.match(r"^(graph|node|edge|subgraph)\b", stmt) or "=" in stmt:
            continue
        if edge_op in stmt:
            chain = [tok.strip().strip('"') for tok in stmt.split(edge_op) if tok.strip()]
            for a, b in zip(chain, chain[1:]):
                raw_edges.append((a, b))
        else:
            tok = stmt.strip().strip('"')
            if re.fullmatch(r"[A-Za-z0-9_]+", tok):
                isolated_nodes.append(tok)

    all_tokens = isolated_nodes + [t for uv in raw_edges for t in uv]
    all_int = all(re.fullmatch(r"\d+", t) for t in all_tokens) if all_tokens else True
    node_labels: dict[int, str] = {}

    if all_int:
        ints = [int(t) for t in all_tokens]
        offset = 1 if any(x == 0 for x in ints) else 0
        num_v = max((x + offset for x in ints), default=0)
        mapped = [(int(u) + offset, int(v) + offset) for u, v in raw_edges]
    else:
        name_to_id: dict[str, int] = {}
        for tok in all_tokens:
            if tok not in name_to_id:
                vid = len(name_to_id) + 1
                name_to_id[tok] = vid
                node_labels[vid] = tok
        num_v = len(name_to_id)
        mapped = [(name_to_id[u], name_to_id[v]) for u, v in raw_edges]

    if directed:
        return Graph(num_vertices=num_v, directed=True, arcs=[Arc(u, v) for u, v in mapped], node_labels=node_labels)
    return Graph(num_vertices=num_v, directed=False, edges=[Edge(u, v) for u, v in mapped], node_labels=node_labels)


def parse_json_instance(text: str) -> InstanceData:
    """Parse a JSON problem instance (graph, matrices, set system, subset sum, string, params)."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("JSON instance must be a JSON object")

    graph: Optional[Graph] = None
    params: dict[str, Any] = {}
    extras: dict[str, Any] = {}

    if "params" in data and isinstance(data["params"], dict):
        params.update(data["params"])

    # Graph fields
    if "edges" in data or "arcs" in data or "vertices" in data:
        directed = bool(data.get("directed", "arcs" in data and "edges" not in data))
        raw_e = data.get("edges", [])
        raw_a = data.get("arcs", [])
        verts = data.get("vertices")
        node_labels: dict[int, str] = {}

        if isinstance(verts, list):
            num_v = len(verts)
            for idx, lbl in enumerate(verts, 1):
                node_labels[idx] = str(lbl)
        elif isinstance(verts, int):
            num_v = verts
        else:
            all_ids = [x for pair in (raw_e + raw_a) for x in pair]
            num_v = max(all_ids, default=0)

        graph = Graph(
            num_vertices=num_v,
            directed=directed,
            edges=[Edge(int(u), int(v)) for u, v in raw_e],
            arcs=[Arc(int(u), int(v)) for u, v in raw_a],
            node_labels=node_labels,
        )

    # All other top-level keys become extras or scalar params
    reserved = {"edges", "arcs", "vertices", "directed", "params"}
    for key, val in data.items():
        if key in reserved:
            continue
        if isinstance(val, (int, bool, str)):
            params[key] = val
        else:
            extras[key] = val

    return InstanceData(graph=graph, params=params, extras=extras)


def load_instance(path: str | Path) -> InstanceData:
    """Auto-detect and load an input instance from a file."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    suffix = p.suffix.lower()

    stripped = text.lstrip()
    if suffix in (".gw", ".leda") or stripped.startswith("LEDA.GRAPH"):
        return InstanceData(graph=parse_leda_graph(text))
    if suffix == ".json" or stripped.startswith("{"):
        return parse_json_instance(text)
    if suffix in (".dot", ".gv") or re.match(r"^(strict\s+)?(di)?graph\b", stripped):
        return InstanceData(graph=parse_dot_graph(text))
    return parse_edge_list(text)
