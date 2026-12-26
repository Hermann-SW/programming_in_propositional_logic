[initial antigravity prompt](initial_antigravity_prompt.txt)  

Sample output of example from below:  
```
hermann@8840hs:~/programming_in_propositional_logic$ python3 sat_solve.py examples/planarity.sat -i examples/graphs/K5_minus_14.gw --horvert
Compiled 'planarity': 109 user vars + 30 internal vars = 139 vars, 1789 clauses (amo=auto, 0.029s)
Result: SAT (solver=builtin, 0.005s)
True variables:
  pos[1,4], pos[2,1], pos[3,5], pos[4,3], pos[5,2], grid[1,1], grid[2,1], grid[3,1], grid[4,1], grid[5,1], grid[6,1], grid[3,2], grid[4,2], grid[5,2], grid[2,3], grid[3,3], grid[5,4], grid[6,4], grid[1,5], grid[2,5], grid[3,5], grid[4,5], grid[5,5], grid[6,5], ecol[{1,2},6], ecol[{1,3},6], ecol[{1,5},5], ecol[{2,3},1], ecol[{2,4},2], ecol[{2,5},5], ecol[{3,4},3], ecol[{3,5},4], ecol[{4,5},3]

Horvert planar representation:
         1  2  3  4  5  6
L5 ( 3): ┬━━━━━┬━━┬━━━━━┬
         │     │  │     │
L4 ( 1): │     │  │  ┬━━┼
         │     │  │  │  │
L3 ( 4): │  ┬━━┼  │  │  │
         │  │  │  │  │  │
L2 ( 5): │  │  ┴━━┴━━┼  │
         │  │        │  │
L1 ( 2): ┴━━┴━━━━━━━━┴━━┴
hermann@8840hs:~/programming_in_propositional_logic$ 
```


# Programming in Propositional Logic (`pipl`)

A `.sat` specification compiler and multi-backend SAT/ILP solver implementing the reductions and techniques from Hermann Stamm-Wilbrandt's technical report **IAI-TR-93-3**, *"Programming in Propositional Logic or Reductions: Back to the Roots (Satisfiability)"*.

## Features

- **Readable `.sat` DSL** closely matching the paper's notation:
  - **Chapter 2 constructs**: `at_most_one`, `at_least_one`, `exactly_one`, `none`, `all`, logical connectives (`not`/`!`, `and`/`&`/`/\`, `or`/`|`/`\/`, `xor`/`^`, `=>`/`->`, `<=>`/`<->`), and indexed quantifiers `AND (...)`, `OR (...)`.
  - **Chapter 3 automatic CNF lowering**:
    - 3.1: Distributing implications over conjunctions (`F => AND_i X_i`).
    - 3.2: Tseitin transformation with positive-polarity common-subexpression elimination (CSE) for disjunctions of conjunctions.
    - 3.3: Equivalence expansion (`X <=> Y`).
  - **Chapter 5 number support**: `bitlen(K)` ($\lceil \log_2(K+1) \rceil$), `ceil_log2(x)`, `bit(x, j)`, integer arithmetic, 1-based array/matrix indexing, and `where` guards.
  - **Chapter 8.1 linear-size cardinality encoding**: `< 3x` clauses with `x - 2` internal variables (2-CNF & Horn), selectable via `--amo pairwise | sequential | auto`.
- **Graph & instance input formats** (auto-detected):
  - **LEDA graph format** (`.gw`, `.leda`) — undirected (`-2`) and directed (`-1`).
  - **Simple edge-list / DIMACS graph format** (`.graph`, `.edgelist`, `.txt`).
  - **Graphviz DOT** (`.dot`, `.gv`).
  - **JSON** (`.json`) — graphs, boolean matrices, set systems, strings, and integer arrays (e.g., Subset Sum).
- **Optional, pluggable solvers** (`--solver`):
  - `auto` — selects `ortools` if installed, otherwise `builtin`.
  - `builtin` — pure-Python CDCL SAT solver (2-watched literals, 1-UIP clause learning + minimization, VSIDS, phase saving, Luby restarts) with zero external dependencies.
  - `ortools` — Google OR-Tools CP-SAT (`ortools.sat.python.cp_model`), if installed.
  - `glpsol` — GNU Linear Programming Kit (`glpsol`) solving the 0-1 ILP encoding in CPLEX LP format.
  - `cplex` — IBM ILOG CPLEX (Python `cplex` package or `cplex` CLI), if installed.
  - `scipy` — SciPy HiGHS MILP solver (`scipy.optimize.milp`).
  - `dimacs` — any external DIMACS SAT solver via `--dimacs-cmd` (e.g., `cadical`, `kissat`, `minisat`).
- **Single or all solutions** (`--all`, `--limit N`), cleanly projected onto declared/user variables so internal variables from Chapters 3.2 and 8.1 never produce duplicate solutions.
- **Horvert ASCII renderer** (`--horvert`) for **4.1.3 Planarity** / **Outerplanarity** solutions.
- **Export** to standard DIMACS CNF (`--emit-dimacs`) or CPLEX LP (`--emit-lp`).

## Quick Start

List available solvers on this machine:

```bash
python3 sat_solve.py --list-solvers
```

### 4.1.3 Planarity Examples

Test $K_5 - \{1, 4\}$ (planar, LEDA format) and render its horvert representation:

```bash
python3 sat_solve.py examples/planarity.sat -i examples/graphs/K5_minus_14.gw --horvert
```

Test $K_5$ (non-planar -> `UNSAT`):

```bash
python3 sat_solve.py examples/planarity.sat -i examples/graphs/K5.gw
```

Test $K_{3,3} - \{1, 4\}$ (planar, LEDA format) using `glpsol`:

```bash
python3 sat_solve.py examples/planarity.sat -i examples/graphs/K33_minus_14.gw --solver glpsol --horvert
```

Test the **high-level** Planarity formula $F$ from page 5 (automatically converted to CNF via Chapter 3.1 & 3.2):

```bash
python3 sat_solve.py examples/planarity_highlevel.sat -i examples/graphs/K5_minus_14.gw --horvert
python3 sat_solve.py examples/planarity_highlevel.sat -i examples/graphs/K5.gw
```

Test **Outerplanarity** ($C_4$ is outerplanar, $K_4$ is planar but not outerplanar):

```bash
python3 sat_solve.py examples/outerplanarity.sat -i examples/graphs/C4.dot --horvert
python3 sat_solve.py examples/outerplanarity.sat -i examples/graphs/K4.gw
```

### Other Chapter 4 & Chapter 5 Examples

```bash
# 4.1.1 Shortest Path (path of length <= K between s and t)
python3 sat_solve.py examples/shortest_path.sat -i examples/graphs/C4.dot -P s=1 -P t=3 -P K=2

# 4.1.4 Strong Connectivity (directed LEDA graph)
python3 sat_solve.py examples/strong_connectivity.sat -i examples/graphs/directed_sc.gw

# 4.2.5 Graph K-Colorability (enumerate all 2-colorings of C4)
python3 sat_solve.py examples/k_colorability.sat -i examples/graphs/C4.dot -P K=2 --all

# 4.2.15 Hamiltonian Path (enumerate all Hamiltonian paths of C4)
python3 sat_solve.py examples/hamiltonian_path.sat -i examples/graphs/C4.dot --all

# 5.1.1 Vertex Cover via binary counting (all size-3 vertex covers of K4)
python3 sat_solve.py examples/vertex_cover_count.sat -i examples/graphs/K4.gw -P K=3 --all

# 5.1.2 Independent Set via binary counting (all size-2 independent sets of C4)
python3 sat_solve.py examples/independent_set_count.sat -i examples/graphs/C4.dot -P K=2 --all

# 5.2.1 Subset Sum (all subsets of [3, 5, 7, 11, 2] summing to 15)
python3 sat_solve.py examples/subset_sum.sat -i examples/graphs/subset_sum_ex.json --all
```

### Export DIMACS CNF or CPLEX LP

```bash
python3 sat_solve.py examples/planarity.sat -i examples/graphs/K4.gw --no-solve --emit-dimacs k4_planar.cnf --emit-lp k4_planar.lp
```

## `.sat` Language Summary

| Construct | Syntax |
|---|---|
| Metadata / Parameters | `problem name;`, `param K;`, `param K = 3;`, `let W = max(1, 2*n - 4);`, `show sel;` |
| Variables | `pos[v, i]`, `grid[x, y]`, `ecol[e, x]`, `[v, i]`, `flag` |
| Connectives | `not`/`!`, `and`/`&`/`/\`, `or`/`\|`/`\/`, `xor`/`^`, `=>`/`->`, `<=>`/`<->` |
| Quantifiers | `AND (v in V, i in 1..n where i != v) formula;` and `OR (...) formula` |
| Chapter 2 Aggregates | `at_most_one { ... }`, `at_least_one { ... }`, `exactly_one { ... }`, `none { ... }`, `all { ... }` |
| Graph Built-ins | `V`, `E`, `A`, `N(v)`, `N_in(v)`, `N_out(v)`, `inc(v)`, `adj_edges(e)`, `triangles`, `cycles(L)` |
| Edge/Arc Patterns | `{u, v} in E`, `{u, v} as e in E`, `(u, v) in A`, `(u, v) as a in A` |
| Set & Math Ops | `a..b`, `\|S\|`, `S1 union S2`, `S1 intersect S2`, `S1 \ S2`, `min`, `max`, `abs`, `bitlen(K)`, `ceil_log2(x)`, `bit(x, j)` |

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
