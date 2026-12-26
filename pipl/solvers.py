"""Pluggable SAT and 0-1 ILP solver backends (builtin CDCL, ortools, glpsol, cplex, scipy, dimacs)."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Optional

from .compiler import CNFInstance


@dataclass
class SolverResult:
    status: str  # "SAT", "UNSAT", "UNKNOWN"
    solutions: list[dict[str, bool]] = field(default_factory=list)
    raw_models: list[dict[int, bool]] = field(default_factory=list)
    solver_name: str = ""
    num_vars: int = 0
    num_clauses: int = 0
    solve_time: float = 0.0
    complete: bool = True


def verify_model(cnf: CNFInstance, model: dict[int, bool]) -> bool:
    """Verify that a variable assignment satisfies every clause in `cnf`."""
    for cl in cnf.clauses:
        sat = False
        for lit in cl:
            v = abs(lit)
            val = model.get(v, False)
            if (lit > 0 and val) or (lit < 0 and not val):
                sat = True
                break
        if not sat:
            return False
    return True


def _model_to_named(
    cnf: CNFInstance, model: dict[int, bool], var_ids: list[int]
) -> dict[str, bool]:
    return {cnf.id_to_var[vid]: bool(model.get(vid, False)) for vid in var_ids}


def _blocking_clause(model: dict[int, bool], project_ids: list[int]) -> list[int]:
    """Build a clause forbidding the current truth assignment on `project_ids`."""
    return [-vid if model.get(vid, False) else vid for vid in project_ids]


# ---------------------------------------------------------------------------
# Solver availability detection
# ---------------------------------------------------------------------------

def available_solvers() -> dict[str, bool]:
    avail: dict[str, bool] = {"builtin": True}

    try:
        import ortools.sat.python.cp_model  # noqa: F401
        avail["ortools"] = True
    except ImportError:
        avail["ortools"] = False

    try:
        import scipy.optimize  # noqa: F401
        avail["scipy"] = hasattr(scipy.optimize, "milp")
    except ImportError:
        avail["scipy"] = False

    avail["glpsol"] = shutil.which("glpsol") is not None

    cplex_py = False
    try:
        import cplex  # noqa: F401
        cplex_py = True
    except ImportError:
        cplex_py = False
    avail["cplex"] = cplex_py or (shutil.which("cplex") is not None)

    return avail


def select_auto_solver() -> str:
    try:
        import ortools.sat.python.cp_model  # noqa: F401
        return "ortools"
    except ImportError:
        return "builtin"


# ---------------------------------------------------------------------------
# 1. Built-in Pure-Python CDCL SAT Solver (2-watched literals, 1-UIP, VSIDS)
# ---------------------------------------------------------------------------

class CDCLSolver:
    """Conflict-Driven Clause Learning (CDCL) SAT solver in pure Python."""

    def __init__(self, num_vars: int, clauses: list[list[int]]):
        self.num_vars = num_vars
        self.ok = True

        # Assignment state: 0 = unassigned, 1 = True, -1 = False
        self.val: list[int] = [0] * (num_vars + 1)
        self.level: list[int] = [0] * (num_vars + 1)
        self.reason: list[int] = [-1] * (num_vars + 1)
        self.phase: list[int] = [1] * (num_vars + 1)  # saved polarity

        self.trail: list[int] = []
        self.trail_lim: list[int] = []
        self.qhead: int = 0

        self.clauses: list[list[int]] = []
        # Fast list-indexed watches: lit -> 2*v if lit > 0 else 2*v + 1
        self.watches: list[list[int]] = [[] for _ in range(2 * num_vars + 2)]

        # VSIDS activity
        self.activity: list[float] = [0.0] * (num_vars + 1)
        self.var_inc: float = 1.0
        self.var_decay: float = 0.95

        for cl in clauses:
            if not self.add_clause(cl):
                self.ok = False
                break

    @staticmethod
    def _widx(lit: int) -> int:
        return (lit << 1) if lit > 0 else ((-lit) << 1) | 1

    def _lit_val(self, lit: int) -> int:
        v = self.val[abs(lit)]
        return v if lit > 0 else -v

    def _cur_level(self) -> int:
        return len(self.trail_lim)

    def _enqueue(self, lit: int, reason_idx: int) -> bool:
        lv = self._lit_val(lit)
        if lv != 0:
            return lv == 1
        v = abs(lit)
        self.val[v] = 1 if lit > 0 else -1
        self.phase[v] = self.val[v]
        self.level[v] = self._cur_level()
        self.reason[v] = reason_idx
        self.trail.append(lit)
        return True

    def _bump_var(self, v: int) -> None:
        self.activity[v] += self.var_inc
        if self.activity[v] > 1e100:
            for i in range(1, self.num_vars + 1):
                self.activity[i] *= 1e-100
            self.var_inc *= 1e-100

    def _decay_vars(self) -> None:
        self.var_inc /= self.var_decay

    def add_clause(self, raw_cl: list[int]) -> bool:
        """Add a top-level clause (must be called at decision level 0)."""
        assert self._cur_level() == 0
        if not self.ok:
            return False

        seen: set[int] = set()
        cl: list[int] = []
        for lit in raw_cl:
            if -lit in seen:
                return True  # Tautology
            lv = self._lit_val(lit)
            if lv == 1:
                return True  # Already satisfied at level 0
            if lv == -1:
                continue  # Falsified at level 0
            if lit not in seen:
                seen.add(lit)
                cl.append(lit)

        if not cl:
            self.ok = False
            return False
        if len(cl) == 1:
            if not self._enqueue(cl[0], -1):
                self.ok = False
                return False
            if self._propagate() != -1:
                self.ok = False
                return False
            return True

        cidx = len(self.clauses)
        self.clauses.append(cl)
        self.watches[self._widx(cl[0])].append(cidx)
        self.watches[self._widx(cl[1])].append(cidx)
        for lit in cl:
            self.activity[abs(lit)] += 0.1
        return True

    def _backtrack(self, target_level: int) -> None:
        if self._cur_level() <= target_level:
            return
        lim = self.trail_lim[target_level]
        trail = self.trail
        val = self.val
        reason = self.reason
        while len(trail) > lim:
            lit = trail.pop()
            v = lit if lit > 0 else -lit
            val[v] = 0
            reason[v] = -1
        del self.trail_lim[target_level:]
        self.qhead = len(trail)

    def _propagate(self) -> int:
        """Unit propagation using 2-watched literals. Returns conflicting clause idx or -1."""
        val = self.val
        level = self.level
        reason = self.reason
        phase = self.phase
        clauses = self.clauses
        watches = self.watches
        trail = self.trail
        cur_lvl = len(self.trail_lim)

        while self.qhead < len(trail):
            p = trail[self.qhead]
            self.qhead += 1
            false_lit = -p
            ws = watches[(false_lit << 1) if false_lit > 0 else ((-false_lit) << 1) | 1]
            i = 0
            j = 0
            n_ws = len(ws)
            while i < n_ws:
                cidx = ws[i]
                i += 1
                cl = clauses[cidx]
                if cl[0] == false_lit:
                    cl[0], cl[1] = cl[1], false_lit

                first = cl[0]
                fv = val[first] if first > 0 else -val[-first]
                if fv == 1:
                    ws[j] = cidx
                    j += 1
                    continue

                found_watch = False
                cl_len = len(cl)
                for k in range(2, cl_len):
                    lit = cl[k]
                    lv = val[lit] if lit > 0 else -val[-lit]
                    if lv != -1:
                        cl[1], cl[k] = lit, false_lit
                        watches[(lit << 1) if lit > 0 else ((-lit) << 1) | 1].append(cidx)
                        found_watch = True
                        break

                if found_watch:
                    continue

                ws[j] = cidx
                j += 1

                if fv == -1:
                    while i < n_ws:
                        ws[j] = ws[i]
                        j += 1
                        i += 1
                    del ws[j:]
                    self.qhead = len(trail)
                    return cidx
                else:
                    if first > 0:
                        val[first] = 1
                        phase[first] = 1
                        level[first] = cur_lvl
                        reason[first] = cidx
                    else:
                        v = -first
                        val[v] = -1
                        phase[v] = -1
                        level[v] = cur_lvl
                        reason[v] = cidx
                    trail.append(first)

            del ws[j:]
        return -1

    def _analyze(self, confl_idx: int) -> tuple[list[int], int]:
        """1-UIP conflict analysis with local learned-clause minimization."""
        cur_lvl = self._cur_level()
        learned: list[int] = [0]
        seen: set[int] = set()
        counter = 0
        p = 0
        idx = len(self.trail) - 1
        cidx = confl_idx

        while True:
            cl = self.clauses[cidx]
            start = 1 if p != 0 else 0
            for k in range(start, len(cl)):
                q = cl[k]
                v = q if q > 0 else -q
                if v not in seen and self.level[v] > 0:
                    seen.add(v)
                    self._bump_var(v)
                    if self.level[v] == cur_lvl:
                        counter += 1
                    else:
                        learned.append(q)

            while True:
                p = self.trail[idx]
                idx -= 1
                pv = p if p > 0 else -p
                if pv in seen:
                    break
            seen.remove(pv)
            counter -= 1
            if counter == 0:
                break
            cidx = self.reason[pv]

        learned[0] = -p
        self._decay_vars()

        # Local learned-clause minimization (drop redundant literals whose entire reason is in `seen` or level 0)
        if len(learned) > 2:
            kept = [learned[0]]
            for k in range(1, len(learned)):
                q = learned[k]
                v = q if q > 0 else -q
                r = self.reason[v]
                if r == -1:
                    kept.append(q)
                    continue
                rcl = self.clauses[r]
                redundant = True
                for m in range(1, len(rcl)):
                    rv = rcl[m] if rcl[m] > 0 else -rcl[m]
                    if self.level[rv] > 0 and rv not in seen:
                        redundant = False
                        break
                if not redundant:
                    kept.append(q)
            learned = kept

        if len(learned) == 1:
            return learned, 0

        best_i = 1
        best_lvl = self.level[abs(learned[1])]
        for k in range(2, len(learned)):
            lvl = self.level[abs(learned[k])]
            if lvl > best_lvl:
                best_lvl = lvl
                best_i = k
        learned[1], learned[best_i] = learned[best_i], learned[1]
        return learned, best_lvl

    def _pick_branch_var(self) -> int:
        best_v = 0
        best_act = -1.0
        val = self.val
        act = self.activity
        for v in range(1, self.num_vars + 1):
            if val[v] == 0 and act[v] > best_act:
                best_act = act[v]
                best_v = v
        return best_v

    @staticmethod
    def _luby(i: int) -> int:
        size = 1
        seq = 0
        while size < i + 1:
            seq += 1
            size = 2 * size + 1
        while size - 1 != i:
            size = (size - 1) >> 1
            seq -= 1
            i = i % size
        return 1 << seq

    def solve(self) -> Optional[dict[int, bool]]:
        if not self.ok:
            return None

        if self._propagate() != -1:
            self.ok = False
            return None

        conflicts = 0
        restart_idx = 0
        restart_limit = 100 * self._luby(restart_idx)

        while True:
            confl = self._propagate()
            if confl != -1:
                conflicts += 1
                if self._cur_level() == 0:
                    self.ok = False
                    return None
                learned, bt_level = self._analyze(confl)
                self._backtrack(bt_level)
                if len(learned) == 1:
                    self._enqueue(learned[0], -1)
                else:
                    cidx = len(self.clauses)
                    self.clauses.append(learned)
                    self.watches[self._widx(learned[0])].append(cidx)
                    self.watches[self._widx(learned[1])].append(cidx)
                    self._enqueue(learned[0], cidx)
            else:
                if conflicts >= restart_limit:
                    self._backtrack(0)
                    restart_idx += 1
                    restart_limit = conflicts + 100 * self._luby(restart_idx)

                v = self._pick_branch_var()
                if v == 0:
                    return {i: (self.val[i] == 1) for i in range(1, self.num_vars + 1)}

                self.trail_lim.append(len(self.trail))
                dec_lit = v if self.phase[v] >= 0 else -v
                self._enqueue(dec_lit, -1)

    def block_and_reset(self, clause: list[int]) -> bool:
        self._backtrack(0)
        return self.add_clause(clause)


def _solve_builtin(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    solver = CDCLSolver(cnf.num_vars, cnf.clauses)
    models: list[dict[int, bool]] = []
    complete = True

    while True:
        model = solver.solve()
        if model is None:
            break
        models.append(model)
        if not all_solutions:
            complete = False
            break
        if max_solutions is not None and len(models) >= max_solutions:
            complete = False
            break
        if not project_ids:
            break
        if not solver.block_and_reset(_blocking_clause(model, project_ids)):
            break

    status = "SAT" if models else "UNSAT"
    return status, models, complete


# ---------------------------------------------------------------------------
# 2. Google OR-Tools CP-SAT Solver
# ---------------------------------------------------------------------------

def _solve_ortools(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    try:
        from ortools.sat.python import cp_model
    except ImportError as exc:
        raise RuntimeError(
            "Solver 'ortools' is not installed (install with: pip install ortools)"
        ) from exc

    model = cp_model.CpModel()
    bvars = {vid: model.NewBoolVar(f"x{vid}") for vid in range(1, cnf.num_vars + 1)}

    for cl in cnf.clauses:
        lits = [bvars[lit] if lit > 0 else bvars[-lit].Not() for lit in cl]
        model.AddBoolOr(lits)

    solver = cp_model.CpSolver()
    models: list[dict[int, bool]] = []
    complete = True

    # If enumerating all solutions over all vars with no projection needed, use callback
    use_callback = all_solutions and set(project_ids) == set(range(1, cnf.num_vars + 1))

    if use_callback:
        class _Collector(cp_model.CpSolverSolutionCallback):
            def __init__(self) -> None:
                super().__init__()
                self.stopped_early = False

            def on_solution_callback(self) -> None:
                m = {vid: bool(self.Value(bvars[vid])) for vid in range(1, cnf.num_vars + 1)}
                models.append(m)
                if max_solutions is not None and len(models) >= max_solutions:
                    self.stopped_early = True
                    self.StopSearch()

        cb = _Collector()
        solver.parameters.enumerate_all_solutions = True
        st = solver.Solve(model, cb)
        if cb.stopped_early:
            complete = False
        if models:
            return "SAT", models, complete
        if st == cp_model.INFEASIBLE:
            return "UNSAT", [], True
        return "UNKNOWN", [], False

    while True:
        st = solver.Solve(model)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if st == cp_model.INFEASIBLE:
                break
            return ("SAT" if models else "UNKNOWN"), models, False
        m = {vid: bool(solver.Value(bvars[vid])) for vid in range(1, cnf.num_vars + 1)}
        models.append(m)
        if not all_solutions:
            complete = False
            break
        if max_solutions is not None and len(models) >= max_solutions:
            complete = False
            break
        if not project_ids:
            break
        blk = _blocking_clause(m, project_ids)
        model.AddBoolOr([bvars[lit] if lit > 0 else bvars[-lit].Not() for lit in blk])

    status = "SAT" if models else "UNSAT"
    return status, models, complete


# ---------------------------------------------------------------------------
# 3. GLPK (glpsol) 0-1 ILP Solver
# ---------------------------------------------------------------------------

def _clause_to_lp_line(idx: int, cl: list[int], prefix: str = "c") -> str:
    terms: list[str] = []
    neg_count = 0
    for lit in cl:
        if lit > 0:
            terms.append(f"+ x{lit}")
        else:
            terms.append(f"- x{-lit}")
            neg_count += 1
    rhs = 1 - neg_count
    if terms:
        lhs = " ".join(terms)
        if lhs.startswith("+ "):
            lhs = lhs[2:]
        return f" {prefix}{idx}: {lhs} >= {rhs}"
    return f" {prefix}{idx}: 0 >= 1"


def _parse_glpk_write_sol(sol_text: str, num_vars: int) -> Optional[dict[int, bool]]:
    """Parse GLPK raw solution file created by `glpsol --write <path>`."""
    # Format of `glpsol --write`:
    #   c ...
    #   s mip <m> <n> <status> <obj>
    #   i <row> <val>
    #   j <col> <val>
    # Status codes for MIP: o = optimal, f = feasible, n = no feasible, u = undefined
    status = None
    model: dict[int, bool] = {}
    for line in sol_text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "s" and len(parts) >= 5:
            status = parts[4]
        elif parts[0] == "j" and len(parts) >= 3:
            col = int(parts[1])
            val = float(parts[2])
            model[col] = val >= 0.5

    if status in ("o", "f"):
        for vid in range(1, num_vars + 1):
            model.setdefault(vid, False)
        return model
    return None


def _solve_glpsol(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    glpsol_bin = shutil.which("glpsol")
    if glpsol_bin is None:
        raise RuntimeError("Solver 'glpsol' not found in PATH")

    base_lp = cnf.export_lp()
    # Split off Binary/End tail so we can append blocking cuts efficiently
    marker = "\nBinary\n"
    if marker in base_lp:
        head, tail = base_lp.split(marker, 1)
        tail = marker + tail
    else:
        head, tail = base_lp.rsplit("\nEnd", 1)
        tail = "\nEnd" + tail

    extra_cuts: list[str] = []
    models: list[dict[int, bool]] = []
    complete = True

    with tempfile.TemporaryDirectory(prefix="pipl_glpk_") as tmpdir:
        lp_path = os.path.join(tmpdir, "model.lp")
        sol_path = os.path.join(tmpdir, "sol.txt")

        cut_idx = 0
        while True:
            lp_text = head + ("\n" + "\n".join(extra_cuts) if extra_cuts else "") + tail
            with open(lp_path, "w", encoding="utf-8") as f:
                f.write(lp_text)
            if os.path.exists(sol_path):
                os.remove(sol_path)

            proc = subprocess.run(
                [glpsol_bin, "--lp", lp_path, "--write", sol_path],
                capture_output=True,
                text=True,
                check=False,
            )
            if not os.path.exists(sol_path):
                if "INFEASIBLE" in proc.stdout.upper() or "NO PRIMAL FEASIBLE" in proc.stdout.upper():
                    break
                raise RuntimeError(
                    f"glpsol failed (rc={proc.returncode}): {proc.stdout}\n{proc.stderr}"
                )

            with open(sol_path, "r", encoding="utf-8") as f:
                sol_text = f.read()

            # Map column order: in LP format, GLPK orders columns by first appearance in constraints/Binary!
            # Wait: to guarantee column j == x{j} regardless of appearance order, use `--output` OR
            # read column names! Let's parse `--output` or guarantee x1..xn appear in order in `Bounds`!
            # WAIT: If we parse `--output` (or put `0 <= x1 <= 1` in order, OR read names from `--output`),
            # we are 100% immune to column reordering! Let's check below — we'll use `--output`!
            m = _parse_glpk_write_sol(sol_text, cnf.num_vars)
            if m is None:
                break
            models.append(m)
            if not all_solutions:
                complete = False
                break
            if max_solutions is not None and len(models) >= max_solutions:
                complete = False
                break
            if not project_ids:
                break
            cut_idx += 1
            extra_cuts.append(_clause_to_lp_line(cut_idx, _blocking_clause(m, project_ids), prefix="blk"))

    status = "SAT" if models else "UNSAT"
    return status, models, complete


def _parse_glpk_output_sol(out_text: str, num_vars: int) -> Optional[dict[int, bool]]:
    """Parse human-readable GLPK `--output` file by variable name `x<id>` (immune to col ordering)."""
    status_line = ""
    for line in out_text.splitlines():
        if line.startswith("Status:"):
            status_line = line.upper()
            break
    if not any(tok in status_line for tok in ("INTEGER OPTIMAL", "OPTIMAL", "FEASIBLE")):
        return None
    if "INFEASIBLE" in status_line or "NO INTEGER FEASIBLE" in status_line:
        return None

    model: dict[int, bool] = {vid: False for vid in range(1, num_vars + 1)}
    in_cols = False
    for line in out_text.splitlines():
        if "Column name" in line and "Activity" in line:
            in_cols = True
            continue
        if in_cols:
            s = line.strip()
            if not s or s.startswith("---"):
                continue
            if s.startswith("Integer feasibility") or s.startswith("Karush-Kuhn") or s.startswith("End of output"):
                break
            parts = s.split()
            # Format: <no> <name> <* or blank> <activity> ...
            if len(parts) >= 4 and parts[1].startswith("x") and parts[1][1:].isdigit():
                vid = int(parts[1][1:])
                # Activity is in parts[3] if parts[2] == '*' else parts[2]
                act_str = parts[3] if parts[2] in ("*", "B", "NL", "NU", "NF", "NS") else parts[2]
                try:
                    model[vid] = float(act_str) >= 0.5
                except ValueError:
                    pass
    return model


def _solve_glpsol_named(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    glpsol_bin = shutil.which("glpsol")
    if glpsol_bin is None:
        raise RuntimeError("Solver 'glpsol' not found in PATH")

    base_lp = cnf.export_lp()
    marker = "\nBinary\n"
    if marker in base_lp:
        head, tail = base_lp.split(marker, 1)
        tail = marker + tail
    else:
        head, tail = base_lp.rsplit("\nEnd", 1)
        tail = "\nEnd" + tail

    extra_cuts: list[str] = []
    models: list[dict[int, bool]] = []
    complete = True

    with tempfile.TemporaryDirectory(prefix="pipl_glpk_") as tmpdir:
        lp_path = os.path.join(tmpdir, "model.lp")
        out_path = os.path.join(tmpdir, "out.txt")

        cut_idx = 0
        while True:
            lp_text = head + ("\n" + "\n".join(extra_cuts) if extra_cuts else "") + tail
            with open(lp_path, "w", encoding="utf-8") as f:
                f.write(lp_text)
            if os.path.exists(out_path):
                os.remove(out_path)

            proc = subprocess.run(
                [glpsol_bin, "--lp", lp_path, "--output", out_path],
                capture_output=True,
                text=True,
                check=False,
            )
            if not os.path.exists(out_path):
                if "INFEASIBLE" in proc.stdout.upper() or "NO PRIMAL FEASIBLE" in proc.stdout.upper():
                    break
                raise RuntimeError(
                    f"glpsol failed (rc={proc.returncode}): {proc.stdout}\n{proc.stderr}"
                )

            with open(out_path, "r", encoding="utf-8") as f:
                out_text = f.read()

            m = _parse_glpk_output_sol(out_text, cnf.num_vars)
            if m is None:
                break
            models.append(m)
            if not all_solutions:
                complete = False
                break
            if max_solutions is not None and len(models) >= max_solutions:
                complete = False
                break
            if not project_ids:
                break
            cut_idx += 1
            extra_cuts.append(_clause_to_lp_line(cut_idx, _blocking_clause(m, project_ids), prefix="blk"))

    status = "SAT" if models else "UNSAT"
    return status, models, complete


# ---------------------------------------------------------------------------
# 4. IBM ILOG CPLEX Solver (Python API or CLI binary)
# ---------------------------------------------------------------------------

def _solve_cplex(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    # Try Python CPLEX API first
    try:
        import cplex as cplex_mod
    except ImportError:
        cplex_mod = None

    if cplex_mod is not None:
        return _solve_cplex_py(cplex_mod, cnf, all_solutions, max_solutions, project_ids)

    cplex_bin = shutil.which("cplex")
    if cplex_bin is None:
        raise RuntimeError(
            "Solver 'cplex' is not available (neither Python 'cplex' package nor 'cplex' binary found in PATH)"
        )
    return _solve_cplex_cli(cplex_bin, cnf, all_solutions, max_solutions, project_ids)


def _solve_cplex_py(
    cplex_mod,
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    prob = cplex_mod.Cplex()
    prob.set_log_stream(None)
    prob.set_results_stream(None)
    prob.set_warning_stream(None)
    prob.set_error_stream(None)

    var_names = [f"x{vid}" for vid in range(1, cnf.num_vars + 1)]
    prob.variables.add(names=var_names, types=[prob.variables.type.binary] * cnf.num_vars)

    lin_exprs = []
    senses = []
    rhs = []
    for cl in cnf.clauses:
        ind = [abs(lit) - 1 for lit in cl]
        val = [1.0 if lit > 0 else -1.0 for lit in cl]
        neg = sum(1 for lit in cl if lit < 0)
        lin_exprs.append([ind, val])
        senses.append("G")
        rhs.append(float(1 - neg))
    if lin_exprs:
        prob.linear_constraints.add(lin_expr=lin_exprs, senses=senses, rhs=rhs)

    models: list[dict[int, bool]] = []
    complete = True
    while True:
        prob.solve()
        st = prob.solution.get_status()
        if not prob.solution.is_primal_feasible():
            break
        vals = prob.solution.get_values()
        m = {vid: (vals[vid - 1] >= 0.5) for vid in range(1, cnf.num_vars + 1)}
        models.append(m)
        if not all_solutions:
            complete = False
            break
        if max_solutions is not None and len(models) >= max_solutions:
            complete = False
            break
        if not project_ids:
            break
        blk = _blocking_clause(m, project_ids)
        ind = [abs(lit) - 1 for lit in blk]
        val = [1.0 if lit > 0 else -1.0 for lit in blk]
        neg = sum(1 for lit in blk if lit < 0)
        prob.linear_constraints.add(lin_expr=[[ind, val]], senses=["G"], rhs=[float(1 - neg)])

    return ("SAT" if models else "UNSAT"), models, complete


def _solve_cplex_cli(
    cplex_bin: str,
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    import xml.etree.ElementTree as ET

    base_lp = cnf.export_lp()
    marker = "\nBinary\n"
    if marker in base_lp:
        head, tail = base_lp.split(marker, 1)
        tail = marker + tail
    else:
        head, tail = base_lp.rsplit("\nEnd", 1)
        tail = "\nEnd" + tail

    extra_cuts: list[str] = []
    models: list[dict[int, bool]] = []
    complete = True

    with tempfile.TemporaryDirectory(prefix="pipl_cplex_") as tmpdir:
        lp_path = os.path.join(tmpdir, "model.lp")
        sol_path = os.path.join(tmpdir, "sol.xml")
        cut_idx = 0

        while True:
            lp_text = head + ("\n" + "\n".join(extra_cuts) if extra_cuts else "") + tail
            with open(lp_path, "w", encoding="utf-8") as f:
                f.write(lp_text)
            if os.path.exists(sol_path):
                os.remove(sol_path)

            subprocess.run(
                [cplex_bin, "-c", f"read {lp_path}", "optimize", f"write {sol_path}", "quit"],
                capture_output=True,
                text=True,
                check=False,
            )
            if not os.path.exists(sol_path):
                break

            tree = ET.parse(sol_path)
            root = tree.getroot()
            m: dict[int, bool] = {vid: False for vid in range(1, cnf.num_vars + 1)}
            for var_el in root.findall(".//variable"):
                name = var_el.attrib.get("name", "")
                if name.startswith("x") and name[1:].isdigit():
                    m[int(name[1:])] = float(var_el.attrib.get("value", "0")) >= 0.5
            models.append(m)
            if not all_solutions:
                complete = False
                break
            if max_solutions is not None and len(models) >= max_solutions:
                complete = False
                break
            if not project_ids:
                break
            cut_idx += 1
            extra_cuts.append(_clause_to_lp_line(cut_idx, _blocking_clause(m, project_ids), prefix="blk"))

    return ("SAT" if models else "UNSAT"), models, complete


# ---------------------------------------------------------------------------
# 5. SciPy HiGHS MILP Solver
# ---------------------------------------------------------------------------

def _solve_scipy(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
) -> tuple[str, list[dict[int, bool]], bool]:
    try:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import csc_matrix
    except ImportError as exc:
        raise RuntimeError("Solver 'scipy' requires scipy>=1.9 and numpy") from exc

    n = cnf.num_vars
    c = np.zeros(n, dtype=float)
    integrality = np.ones(n, dtype=int)
    bounds = Bounds(lb=np.zeros(n), ub=np.ones(n))

    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    lbs: list[float] = []

    def append_clause(cl: list[int]) -> None:
        r = len(lbs)
        neg = 0
        for lit in cl:
            rows.append(r)
            cols.append(abs(lit) - 1)
            if lit > 0:
                data.append(1.0)
            else:
                data.append(-1.0)
                neg += 1
        lbs.append(float(1 - neg))

    for cl in cnf.clauses:
        append_clause(cl)

    models: list[dict[int, bool]] = []
    complete = True

    while True:
        m_rows = len(lbs)
        A = csc_matrix((data, (rows, cols)), shape=(m_rows, n))
        constraints = LinearConstraint(A, lb=np.array(lbs, dtype=float), ub=np.full(m_rows, np.inf))
        res = milp(c=c, integrality=integrality, bounds=bounds, constraints=constraints)
        if not res.success or res.x is None:
            break
        m = {vid: bool(res.x[vid - 1] >= 0.5) for vid in range(1, n + 1)}
        models.append(m)
        if not all_solutions:
            complete = False
            break
        if max_solutions is not None and len(models) >= max_solutions:
            complete = False
            break
        if not project_ids:
            break
        append_clause(_blocking_clause(m, project_ids))

    return ("SAT" if models else "UNSAT"), models, complete


# ---------------------------------------------------------------------------
# 6. External DIMACS CNF Solver
# ---------------------------------------------------------------------------

def _parse_dimacs_output(stdout: str, num_vars: int) -> Optional[dict[int, bool]]:
    sat: Optional[bool] = None
    model: dict[int, bool] = {}
    for line in stdout.splitlines():
        s = line.strip()
        if s.startswith("s "):
            if "UNSATISFIABLE" in s:
                sat = False
            elif "SATISFIABLE" in s:
                sat = True
        elif s.startswith("v "):
            for tok in s[2:].split():
                val = int(tok)
                if val == 0:
                    continue
                model[abs(val)] = val > 0
        elif s == "UNSAT":
            sat = False
        elif s == "SAT":
            sat = True
    if sat is True:
        for vid in range(1, num_vars + 1):
            model.setdefault(vid, False)
        return model
    return None


def _solve_dimacs(
    cnf: CNFInstance,
    all_solutions: bool,
    max_solutions: Optional[int],
    project_ids: list[int],
    dimacs_cmd: Optional[str],
) -> tuple[str, list[dict[int, bool]], bool]:
    if not dimacs_cmd:
        raise RuntimeError("Solver 'dimacs' requires --dimacs-cmd '<solver command>'")

    cmd_parts = shlex.split(dimacs_cmd)
    extra_clauses: list[list[int]] = []
    models: list[dict[int, bool]] = []
    complete = True

    with tempfile.TemporaryDirectory(prefix="pipl_dimacs_") as tmpdir:
        cnf_path = os.path.join(tmpdir, "formula.cnf")
        while True:
            all_cls = cnf.clauses + extra_clauses
            nvars = max(cnf.num_vars, 1)
            lines = [f"p cnf {nvars} {len(all_cls)}"]
            for cl in all_cls:
                lines.append(" ".join(str(l) for l in cl) + " 0")
            with open(cnf_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")

            proc = subprocess.run(
                cmd_parts + [cnf_path],
                capture_output=True,
                text=True,
                check=False,
            )
            m = _parse_dimacs_output(proc.stdout, cnf.num_vars)
            if m is None:
                break
            models.append(m)
            if not all_solutions:
                complete = False
                break
            if max_solutions is not None and len(models) >= max_solutions:
                complete = False
                break
            if not project_ids:
                break
            extra_clauses.append(_blocking_clause(m, project_ids))

    return ("SAT" if models else "UNSAT"), models, complete


# ---------------------------------------------------------------------------
# Unified entry point
# ---------------------------------------------------------------------------

def solve_cnf(
    cnf: CNFInstance,
    solver: str = "auto",
    all_solutions: bool = False,
    max_solutions: Optional[int] = None,
    project_ids: Optional[list[int]] = None,
    dimacs_cmd: Optional[str] = None,
    verify: bool = True,
) -> SolverResult:
    t0 = time.perf_counter()

    chosen = select_auto_solver() if solver == "auto" else solver
    proj = list(cnf.show_var_ids) if project_ids is None else list(project_ids)

    # Fast-path trivial UNSAT / empty formula
    if cnf.unsat or any(len(cl) == 0 for cl in cnf.clauses):
        return SolverResult(
            status="UNSAT",
            solutions=[],
            raw_models=[],
            solver_name=chosen,
            num_vars=cnf.num_vars,
            num_clauses=cnf.num_clauses,
            solve_time=time.perf_counter() - t0,
            complete=True,
        )

    if cnf.num_vars == 0:
        return SolverResult(
            status="SAT",
            solutions=[{}],
            raw_models=[{}],
            solver_name=chosen,
            num_vars=0,
            num_clauses=cnf.num_clauses,
            solve_time=time.perf_counter() - t0,
            complete=True,
        )

    if chosen == "builtin":
        status, raw_models, complete = _solve_builtin(cnf, all_solutions, max_solutions, proj)
    elif chosen == "ortools":
        status, raw_models, complete = _solve_ortools(cnf, all_solutions, max_solutions, proj)
    elif chosen == "glpsol":
        status, raw_models, complete = _solve_glpsol_named(cnf, all_solutions, max_solutions, proj)
    elif chosen == "cplex":
        status, raw_models, complete = _solve_cplex(cnf, all_solutions, max_solutions, proj)
    elif chosen == "scipy":
        status, raw_models, complete = _solve_scipy(cnf, all_solutions, max_solutions, proj)
    elif chosen == "dimacs":
        status, raw_models, complete = _solve_dimacs(cnf, all_solutions, max_solutions, proj, dimacs_cmd)
    else:
        raise ValueError(
            f"Unknown solver '{chosen}'. Choose from: auto, builtin, ortools, glpsol, cplex, scipy, dimacs"
        )

    if verify:
        for m in raw_models:
            if not verify_model(cnf, m):
                raise AssertionError(f"Solver '{chosen}' returned an invalid model!")

    named_sols = [_model_to_named(cnf, m, cnf.show_var_ids) for m in raw_models]

    return SolverResult(
        status=status,
        solutions=named_sols,
        raw_models=raw_models,
        solver_name=chosen,
        num_vars=cnf.num_vars,
        num_clauses=cnf.num_clauses,
        solve_time=time.perf_counter() - t0,
        complete=complete,
    )
