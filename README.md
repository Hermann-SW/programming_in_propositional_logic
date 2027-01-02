[initial antigravity prompt](initial_antigravity_prompt.txt) took 11min to process and created 31 files.  

Sample output of example from below ...  
```
$ python3 sat_solve.py examples/planarity_highlevel.sat -i examples/graphs/K5_minus_14.gw --horvert -q
Compiled 'planarity_highlevel': 55 user vars + 150 internal vars = 205 vars, 700 clauses (amo=auto, 0.021s)
Result: SAT (solver=builtin, 0.005s)

Horvert planar representation:
         1  2  3  4  5  6
L5 ( 5): ┬━━┬━━━━━┬━━┬━━━
         │  │     │  │
L4 ( 4): │  │     │  ┼━━┬
         │  │     │  │  │
L3 ( 1): │  ┼━━┬  │  │  │
         │  │  │  │  │  │
L2 ( 3): │  │  ┼━━┴━━┴  │
         │  │  │        │
L1 ( 2): ┴━━┴━━┴━━━━━━━━┴
$
```
... ([examples/planarity_highlevel.sat](examples/planarity_highlevel.sat) and [examples/graphs/K5_minus_14.gw](examples/graphs/K5_minus_14.gw)):  
<img width="990" height="670" alt="image" src="https://github.com/user-attachments/assets/77f7eb9a-3ed9-4f39-98f8-1633dd2419d5" />


# Programming in Propositional Logic (`pipl`)

A `.sat` specification compiler and multi-backend SAT/ILP solver implementing the reductions and techniques from Hermann Stamm-Wilbrandt's technical report [IAI-TR-93-3.ps.pdf](https://raw.githubusercontent.com/Hermann-SW/programming_in_propositional_logic/main/IAI-TR-93-3.ps.pdf), *"Programming in Propositional Logic or Reductions: Back to the Roots (Satisfiability)"*.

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

# Integer Factorization (N passed directly as integer; uses PARI/GP-style binary(N))
python3 sat_solve.py examples/factorize.sat -P N=143 --decode-bits
python3 sat_solve.py examples/factorize_highlevel.sat -P N=60 --all --decode-bits -q
python3 sat_solve.py examples/factorize_highlevel.sat -P N=97   # prime -> UNSAT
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
| Set & Math Ops | `a..b`, `\|S\|`, `S1 union S2`, `S1 intersect S2`, `S1 \ S2`, `min`, `max`, `abs`, `bitlen(K)`, `ceil_log2(x)`, `bit(x, j)`, `binary(x)` |

## Antigravity IDE / VS Code Syntax Highlighting

A TextMate grammar extension for `.sat` files (highlighting keywords, quantifiers, Chapter 2 aggregates, operators, built-ins, variable names, and `#` comments, plus `Ctrl+/` comment toggling and bracket matching) is provided in `vscode-sat/`, along with a pre-built `.vsix` package (`vscode-sat/pipl-sat-0.1.0.vsix`).

**Option 1 — Install from VSIX in the UI (recommended):**

1. Open the Extensions view (`Ctrl+Shift+X` on Linux/Windows, `Cmd+Shift+X` on macOS).
2. Click the **`...`** (Views and More Actions) menu in the top-right of the Extensions panel.
3. Select **Install from VSIX...** and pick `vscode-sat/pipl-sat-0.1.0.vsix`.
4. Reload the window if prompted (`Ctrl+Shift+P` → **Developer: Reload Window**).

**Option 2 — Install from the command line:**

```bash
# Antigravity IDE
antigravity --install-extension vscode-sat/pipl-sat-0.1.0.vsix

# Or VS Code
code --install-extension vscode-sat/pipl-sat-0.1.0.vsix
```

**Option 3 — Rebuild the `.vsix` after editing the grammar (no npm/vsce required):**

```bash
python3 vscode-sat/build_vsix.py
```

## Vim Syntax Highlighting

Vim filetype detection and syntax files for `.sat` are provided in `vim/ftdetect/sat.vim` and `vim/syntax/sat.vim`.

Install via copy into `~/.vim`:

```bash
mkdir -p ~/.vim/ftdetect ~/.vim/syntax
cp vim/ftdetect/sat.vim ~/.vim/ftdetect/
cp vim/syntax/sat.vim ~/.vim/syntax/
```

Or install as a Vim 8+/9+ native package (symlinked directly to this repo):

```bash
mkdir -p ~/.vim/pack/pipl/start
ln -s "$(pwd)/vim" ~/.vim/pack/pipl/start/pipl-sat
```

Ensure `syntax on` and `filetype plugin indent on` (or `filetype on`) are enabled in `~/.vimrc`.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
