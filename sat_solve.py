#!/usr/bin/env python3
"""CLI for Programming in Propositional Logic (IAI-TR-93-3) SAT processor."""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path
from typing import Any

from pipl.compiler import CompileError, compile_program
from pipl.horvert import render_horvert
from pipl.inputs import InstanceData, load_instance
from pipl.parser import ParseError, parse_sat
from pipl.solvers import available_solvers, solve_cnf


def _decode_bit_arrays(sol: dict[str, bool]) -> dict[str, int]:
    """Decode 0-indexed 1D bit-array variable families (e.g. p[0], p[1], ...) into ints."""
    bits_by_family: dict[str, dict[int, bool]] = {}
    for name, val in sol.items():
        m = re.fullmatch(r"([A-Za-z_]\w*)\[(\d+)\]", name)
        if m:
            fam, idx = m.group(1), int(m.group(2))
            bits_by_family.setdefault(fam, {})[idx] = val
    decoded: dict[str, int] = {}
    for fam, bmap in bits_by_family.items():
        if 0 in bmap:
            total = 0
            for idx, b in bmap.items():
                if b:
                    total |= 1 << idx
            decoded[fam] = total
    return decoded


def _parse_param_arg(spec: str) -> tuple[str, Any]:
    if "=" not in spec:
        raise argparse.ArgumentTypeError(f"Parameter must have form NAME=VALUE, got {spec!r}")
    key, raw = spec.split("=", 1)
    key = key.strip()
    raw = raw.strip()
    if re.fullmatch(r"-?\d+", raw):
        return key, int(raw)
    if raw.lower() == "true":
        return key, True
    if raw.lower() == "false":
        return key, False
    return key, raw


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sat_solve.py",
        description=(
            "Compile and solve propositional logic reductions (.sat) from "
            "IAI-TR-93-3 ('Programming in Propositional Logic')."
        ),
    )
    p.add_argument("sat_file", nargs="?", help="Path to the .sat specification file")
    p.add_argument(
        "-i", "--input",
        dest="input_file",
        help="Input instance file (LEDA .gw/.leda, edge-list .graph, Graphviz .dot, or .json)",
    )
    p.add_argument(
        "-P", "--param",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="Override or specify a scalar parameter (e.g. -P K=3 -P s=1 -P t=5)",
    )
    p.add_argument(
        "-s", "--solver",
        default="auto",
        choices=["auto", "builtin", "ortools", "glpsol", "cplex", "scipy", "dimacs"],
        help="SAT/ILP solver backend (default: auto)",
    )
    p.add_argument(
        "--dimacs-cmd",
        help="External DIMACS solver command when using --solver dimacs (e.g. 'cadical' or 'kissat')",
    )
    p.add_argument(
        "--amo",
        default="auto",
        choices=["auto", "pairwise", "sequential"],
        help="at_most_one encoding: pairwise (Ch. 2), sequential (Ch. 8.1), or auto (default)",
    )
    p.add_argument(
        "-a", "--all",
        dest="all_solutions",
        action="store_true",
        help="Enumerate all solutions (projected onto displayed/user variables)",
    )
    p.add_argument(
        "-n", "--limit",
        type=int,
        default=None,
        help="Maximum number of solutions to find (implies --all when > 1)",
    )
    p.add_argument(
        "--project",
        default="show",
        choices=["show", "user", "all"],
        help="Variable set to project distinct solutions onto when using --all (default: show)",
    )
    p.add_argument(
        "--show-false",
        action="store_true",
        help="Print false variables as well as true variables in each solution",
    )
    p.add_argument(
        "--horvert",
        action="store_true",
        help="Render ASCII horvert embedding for 4.1.3 Planarity / Outerplanarity solutions",
    )
    p.add_argument(
        "--decode-bits",
        action="store_true",
        help="Decode 0-indexed binary bit-array variables (e.g. p[0..k], q[0..k]) as integers",
    )
    p.add_argument(
        "--emit-dimacs",
        metavar="PATH",
        help="Write compiled CNF formula in DIMACS format to PATH",
    )
    p.add_argument(
        "--emit-lp",
        metavar="PATH",
        help="Write compiled 0-1 ILP formulation in CPLEX LP format to PATH",
    )
    p.add_argument(
        "--no-solve",
        action="store_true",
        help="Compile only (useful together with --emit-dimacs / --emit-lp)",
    )
    p.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress individual solution variable listings (only print summary)",
    )
    p.add_argument(
        "--list-solvers",
        action="store_true",
        help="List supported solver backends and whether each is available on this system",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.list_solvers:
        avail = available_solvers()
        print("Available solver backends:")
        for name, ok in avail.items():
            mark = "available" if ok else "not installed"
            print(f"  {name:<10} : {mark}")
        print("  dimacs     : external command (requires --dimacs-cmd)")
        return 0

    if not args.sat_file:
        parser.error("sat_file is required (or pass --list-solvers)")

    # Parse CLI parameters
    cli_params: dict[str, Any] = {}
    for spec in args.param:
        k, v = _parse_param_arg(spec)
        cli_params[k] = v

    # Load .sat source
    sat_path = Path(args.sat_file)
    try:
        source = sat_path.read_text(encoding="utf-8")
        program = parse_sat(source)
    except (OSError, ParseError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    # Load input instance (optional if .sat is self-contained)
    if args.input_file:
        try:
            instance = load_instance(args.input_file)
        except (OSError, ValueError) as exc:
            print(f"Error loading input '{args.input_file}': {exc}", file=sys.stderr)
            return 2
    else:
        instance = InstanceData()

    # Compile to CNF
    t0 = time.perf_counter()
    try:
        cnf = compile_program(
            program=program,
            instance=instance,
            cli_params=cli_params,
            amo_encoding=args.amo,
        )
    except CompileError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    compile_time = time.perf_counter() - t0

    if args.emit_dimacs:
        Path(args.emit_dimacs).write_text(cnf.export_dimacs(), encoding="utf-8")
        print(f"Wrote DIMACS CNF to {args.emit_dimacs}")

    if args.emit_lp:
        Path(args.emit_lp).write_text(cnf.export_lp(), encoding="utf-8")
        print(f"Wrote CPLEX LP to {args.emit_lp}")

    print(
        f"Compiled '{program.name or sat_path.stem}': "
        f"{len(cnf.user_var_ids)} user vars + {cnf.num_aux_vars} internal vars "
        f"= {cnf.num_vars} vars, {cnf.num_clauses} clauses "
        f"(amo={args.amo}, {compile_time:.3f}s)"
    )

    if args.no_solve:
        return 0

    all_sols = args.all_solutions or (args.limit is not None and args.limit > 1)
    if args.project == "show":
        proj_ids = cnf.show_var_ids
    elif args.project == "user":
        proj_ids = cnf.user_var_ids
    else:
        proj_ids = list(range(1, cnf.num_vars + 1))

    try:
        res = solve_cnf(
            cnf=cnf,
            solver=args.solver,
            all_solutions=all_sols,
            max_solutions=args.limit,
            project_ids=proj_ids,
            dimacs_cmd=args.dimacs_cmd,
        )
    except (RuntimeError, ValueError) as exc:
        print(f"Solver error: {exc}", file=sys.stderr)
        return 3

    if res.status == "UNSAT":
        print(f"Result: UNSAT (solver={res.solver_name}, {res.solve_time:.3f}s)")
        return 1

    if res.status != "SAT":
        print(f"Result: {res.status} (solver={res.solver_name}, {res.solve_time:.3f}s)")
        return 4

    suffix = ""
    if all_sols:
        suffix = f", {len(res.solutions)} solution(s)" + ("" if res.complete else " [limit reached]")
    print(f"Result: SAT (solver={res.solver_name}{suffix}, {res.solve_time:.3f}s)")

    if not args.quiet or args.horvert or args.decode_bits:
        for idx, sol in enumerate(res.solutions, 1):
            if all_sols:
                print(f"\n--- Solution #{idx} ---")
            if not args.quiet:
                if args.show_false:
                    items = [f"{k}={'1' if v else '0'}" for k, v in sol.items()]
                else:
                    items = [k for k, v in sol.items() if v]
                print("True variables:" if not args.show_false else "Assignment:")
                print("  " + (", ".join(items) if items else "(none)"))

            if args.decode_bits:
                decoded = _decode_bit_arrays(sol)
                if decoded:
                    parts = [f"{fam} = {val} (0b{val:b})" for fam, val in decoded.items()]
                    print("Decoded integers: " + ", ".join(parts))

            if args.horvert:
                diagram = render_horvert(sol, graph=instance.graph)
                if diagram:
                    print("\nHorvert planar representation:")
                    print(diagram)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
