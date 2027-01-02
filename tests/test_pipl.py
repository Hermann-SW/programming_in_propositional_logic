"""Comprehensive test suite for Programming in Propositional Logic (PIPL)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pipl.compiler import compile_program
from pipl.horvert import render_horvert
from pipl.inputs import InstanceData, load_instance, parse_dot_graph, parse_edge_list, parse_leda_graph
from pipl.parser import parse_sat
from pipl.solvers import available_solvers, solve_cnf, verify_model

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
GRAPHS = EXAMPLES / "graphs"


def _run(
    sat_name: str,
    input_path: Path | None = None,
    params: dict | None = None,
    solver: str = "builtin",
    amo: str = "auto",
    all_solutions: bool = False,
    max_solutions: int | None = None,
):
    prog = parse_sat((EXAMPLES / sat_name).read_text(encoding="utf-8"))
    inst = load_instance(input_path) if input_path else InstanceData()
    cnf = compile_program(prog, inst, cli_params=params, amo_encoding=amo)
    res = solve_cnf(
        cnf,
        solver=solver,
        all_solutions=all_solutions,
        max_solutions=max_solutions,
    )
    return cnf, res, inst


class TestInputLoaders(unittest.TestCase):
    def test_leda_undirected(self):
        inst = load_instance(GRAPHS / "K5_minus_14.gw")
        self.assertIsNotNone(inst.graph)
        assert inst.graph is not None
        self.assertFalse(inst.graph.directed)
        self.assertEqual(len(inst.graph.vertices), 5)
        self.assertEqual(len(inst.graph.edges), 9)

    def test_leda_directed(self):
        inst = load_instance(GRAPHS / "directed_sc.gw")
        assert inst.graph is not None
        self.assertTrue(inst.graph.directed)
        self.assertEqual(len(inst.graph.vertices), 4)
        self.assertEqual(len(inst.graph.arcs), 5)

    def test_edge_list_and_dot(self):
        k3 = load_instance(GRAPHS / "K3.graph")
        assert k3.graph is not None
        self.assertEqual(len(k3.graph.vertices), 3)
        self.assertEqual(len(k3.graph.edges), 3)
        self.assertEqual(len(k3.graph.triangles()), 1)

        c4 = load_instance(GRAPHS / "C4.dot")
        assert c4.graph is not None
        self.assertEqual(len(c4.graph.vertices), 4)
        self.assertEqual(len(c4.graph.edges), 4)
        self.assertEqual(len(c4.graph.simple_cycles(4)), 1)


class TestPlanarity(unittest.TestCase):
    def test_k5_minus_14_planar_and_horvert(self):
        cnf, res, inst = _run("planarity.sat", GRAPHS / "K5_minus_14.gw")
        self.assertEqual(res.status, "SAT")
        self.assertEqual(len(res.solutions), 1)
        diagram = render_horvert(res.solutions[0], inst.graph)
        self.assertIsNotNone(diagram)
        self.assertIn("L5", diagram)
        self.assertIn("L1", diagram)

    def test_k5_non_planar(self):
        _, res, _ = _run("planarity.sat", GRAPHS / "K5.gw")
        self.assertEqual(res.status, "UNSAT")

    def test_k33_minus_14_planar(self):
        _, res, inst = _run("planarity.sat", GRAPHS / "K33_minus_14.gw")
        self.assertEqual(res.status, "SAT")
        diagram = render_horvert(res.solutions[0], inst.graph)
        self.assertIsNotNone(diagram)

    def test_planarity_highlevel_chapter3(self):
        _, res_sat, inst = _run("planarity_highlevel.sat", GRAPHS / "K5_minus_14.gw")
        self.assertEqual(res_sat.status, "SAT")
        self.assertIsNotNone(render_horvert(res_sat.solutions[0], inst.graph))

        _, res_unsat, _ = _run("planarity_highlevel.sat", GRAPHS / "K5.gw")
        self.assertEqual(res_unsat.status, "UNSAT")

    def test_outerplanarity(self):
        _, res_c4, _ = _run("outerplanarity.sat", GRAPHS / "C4.dot")
        self.assertEqual(res_c4.status, "SAT")

        _, res_k4, _ = _run("outerplanarity.sat", GRAPHS / "K4.gw")
        self.assertEqual(res_k4.status, "UNSAT")


class TestChapter4And5Reductions(unittest.TestCase):
    def test_shortest_path(self):
        _, res_ok, _ = _run("shortest_path.sat", GRAPHS / "C4.dot", params={"s": 1, "t": 3, "K": 2})
        self.assertEqual(res_ok.status, "SAT")

        _, res_no, _ = _run("shortest_path.sat", GRAPHS / "C4.dot", params={"s": 1, "t": 3, "K": 1})
        self.assertEqual(res_no.status, "UNSAT")

    def test_strong_connectivity(self):
        _, res_sc, _ = _run("strong_connectivity.sat", GRAPHS / "directed_sc.gw")
        self.assertEqual(res_sc.status, "SAT")

        _, res_not, _ = _run("strong_connectivity.sat", GRAPHS / "directed_not_sc.graph")
        self.assertEqual(res_not.status, "UNSAT")

    def test_k_colorability_all_solutions(self):
        # C4 with K=2 has exactly 2 proper 2-colorings
        _, res_2, _ = _run("k_colorability.sat", GRAPHS / "C4.dot", params={"K": 2}, all_solutions=True)
        self.assertEqual(res_2.status, "SAT")
        self.assertEqual(len(res_2.solutions), 2)

        # K4 is not 3-colorable, is 4-colorable with 4! = 24 colorings
        _, res_k4_3, _ = _run("k_colorability.sat", GRAPHS / "K4.gw", params={"K": 3})
        self.assertEqual(res_k4_3.status, "UNSAT")

        _, res_k4_4, _ = _run("k_colorability.sat", GRAPHS / "K4.gw", params={"K": 4}, all_solutions=True)
        self.assertEqual(res_k4_4.status, "SAT")
        self.assertEqual(len(res_k4_4.solutions), 24)

    def test_hamiltonian_path(self):
        # C4 has 8 directed Hamiltonian paths (4 starting vertices * 2 directions)
        _, res, _ = _run("hamiltonian_path.sat", GRAPHS / "C4.dot", all_solutions=True)
        self.assertEqual(res.status, "SAT")
        self.assertEqual(len(res.solutions), 8)

    def test_vertex_cover_chapter4_vs_chapter5(self):
        # K4 needs at least 3 vertices in a vertex cover
        _, res_no, _ = _run("vertex_cover.sat", GRAPHS / "K4.gw", params={"K": 2})
        self.assertEqual(res_no.status, "UNSAT")

        _, res_c5_no, _ = _run("vertex_cover_count.sat", GRAPHS / "K4.gw", params={"K": 2})
        self.assertEqual(res_c5_no.status, "UNSAT")

        _, res_c5_yes, _ = _run("vertex_cover_count.sat", GRAPHS / "K4.gw", params={"K": 3}, all_solutions=True)
        self.assertEqual(res_c5_yes.status, "SAT")
        self.assertEqual(len(res_c5_yes.solutions), 4)

    def test_independent_set_chapter5(self):
        _, res_yes, _ = _run("independent_set_count.sat", GRAPHS / "C4.dot", params={"K": 2}, all_solutions=True)
        self.assertEqual(res_yes.status, "SAT")
        self.assertEqual(len(res_yes.solutions), 2)

        _, res_no, _ = _run("independent_set_count.sat", GRAPHS / "C4.dot", params={"K": 3})
        self.assertEqual(res_no.status, "UNSAT")

    def test_subset_sum_chapter5(self):
        _, res, _ = _run("subset_sum.sat", GRAPHS / "subset_sum_ex.json", all_solutions=True)
        self.assertEqual(res.status, "SAT")
        self.assertEqual(len(res.solutions), 1)
        picked = sorted(k for k, v in res.solutions[0].items() if v)
        self.assertEqual(picked, ["pick[1]", "pick[2]", "pick[3]"])

        # Multiple solutions case: [3, 5, 7, 11, 4], B=15 -> {3,5,7} and {11,4}
        prog = parse_sat((EXAMPLES / "subset_sum.sat").read_text(encoding="utf-8"))
        inst = InstanceData(params={"B": 15}, extras={"A": [3, 5, 7, 11, 4]})
        cnf = compile_program(prog, inst)
        res2 = solve_cnf(cnf, solver="builtin", all_solutions=True)
        self.assertEqual(res2.status, "SAT")
        self.assertEqual(len(res2.solutions), 2)

    def test_factorize_and_binary_builtin(self):
        def decode_pq(sol: dict[str, bool]) -> tuple[int, int]:
            p = sum(1 << int(k[2:-1]) for k, v in sol.items() if v and k.startswith("p["))
            q = sum(1 << int(k[2:-1]) for k, v in sol.items() if v and k.startswith("q["))
            return p, q

        for sat_file in ("factorize.sat", "factorize_highlevel.sat"):
            # Primes (and 1) must be UNSAT
            for prime in (1, 2, 3, 13, 97):
                with self.subTest(sat=sat_file, prime=prime):
                    _, res, _ = _run(sat_file, params={"N": prime})
                    self.assertEqual(res.status, "UNSAT")

            # Composites: verify single and all factorizations
            expected = {
                4: {(2, 2)},
                9: {(3, 3)},
                12: {(2, 6), (3, 4)},
                15: {(3, 5)},
                25: {(5, 5)},
                60: {(2, 30), (3, 20), (4, 15), (5, 12), (6, 10)},
                143: {(11, 13)},
                10403: {(101, 103)},
            }
            for n, pairs in expected.items():
                with self.subTest(sat=sat_file, N=n):
                    _, res, _ = _run(sat_file, params={"N": n}, all_solutions=True)
                    self.assertEqual(res.status, "SAT")
                    got = {decode_pq(s) for s in res.solutions}
                    self.assertEqual(got, pairs)
                    for p, q in got:
                        self.assertEqual(p * q, n)
                        self.assertGreaterEqual(p, 2)
                        self.assertLessEqual(p, q)


class TestChapter8EncodingsAndSolvers(unittest.TestCase):
    def test_amo_pairwise_vs_sequential_equivalence(self):
        # Verify Chapter 2 pairwise vs Chapter 8.1 sequential produce identical projected solutions
        cnf_pw, res_pw, _ = _run("k_colorability.sat", GRAPHS / "K4.gw", params={"K": 4}, amo="pairwise", all_solutions=True)
        cnf_sq, res_sq, _ = _run("k_colorability.sat", GRAPHS / "K4.gw", params={"K": 4}, amo="sequential", all_solutions=True)
        self.assertEqual(cnf_pw.num_aux_vars, 0)
        self.assertGreater(cnf_sq.num_aux_vars, 0)
        self.assertEqual(len(res_pw.solutions), 24)
        self.assertEqual(len(res_sq.solutions), 24)

        # For large x, sequential must have strictly fewer clauses than pairwise (< 3x vs x*(x-1)/2)
        src = "exactly_one { x[i] | i in 1..20 };"
        prog = parse_sat(src)
        c_pw = compile_program(prog, InstanceData(), amo_encoding="pairwise")
        c_sq = compile_program(prog, InstanceData(), amo_encoding="sequential")
        self.assertEqual(c_pw.num_clauses, 1 + 20 * 19 // 2)  # 191 clauses
        self.assertEqual(c_sq.num_clauses, 1 + 3 * 20 - 5)    # 56 clauses (<= 3*20!)
        self.assertEqual(c_sq.num_aux_vars, 18)               # x - 2 internal vars

        # All solutions projected onto x[1..20] must be exactly 20
        r_sq = solve_cnf(c_sq, solver="builtin", all_solutions=True)
        self.assertEqual(len(r_sq.solutions), 20)

    def test_all_available_solvers_agree(self):
        avail = available_solvers()
        solvers_to_test = [name for name, ok in avail.items() if ok]
        self.assertIn("builtin", solvers_to_test)

        for s in solvers_to_test:
            with self.subTest(solver=s):
                # SAT + all solutions on C4 2-colorability
                _, res_c4, _ = _run("k_colorability.sat", GRAPHS / "C4.dot", params={"K": 2}, solver=s, all_solutions=True)
                self.assertEqual(res_c4.status, "SAT")
                self.assertEqual(len(res_c4.solutions), 2)

                # UNSAT on K4 3-colorability
                _, res_k4, _ = _run("k_colorability.sat", GRAPHS / "K4.gw", params={"K": 3}, solver=s)
                self.assertEqual(res_k4.status, "UNSAT")

                # SAT on K5 - {1,4} Planarity
                _, res_pl, _ = _run("planarity.sat", GRAPHS / "K5_minus_14.gw", solver=s)
                self.assertEqual(res_pl.status, "SAT")

    def test_dimacs_and_lp_exports(self):
        cnf, _, _ = _run("planarity.sat", GRAPHS / "K4.gw")
        dimacs = cnf.export_dimacs()
        self.assertIn("p cnf ", dimacs)
        lp = cnf.export_lp()
        self.assertIn("Minimize", lp)
        self.assertIn("Subject To", lp)
        self.assertIn("Binary", lp)


if __name__ == "__main__":
    unittest.main()
