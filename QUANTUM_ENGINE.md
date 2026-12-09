# Quantum engine

`packages/quantum-core/qstudio_quantum` is the scientific core of Q-Studio. It is plain Python + NumPy, has no framework SDK dependency, and is used by both the API (static conversion and validation) and the worker (execution).

```
gates.py        gate catalogue: names, arity, parameters, matrices
qsir.py         QSIR data model, validation, parameters, metrics, hashing
simulator.py    statevector / density-matrix engine, noise, sampling, state views
parsers/        code → QSIR: OpenQASM 2/3, Qiskit, Cirq, PennyLane (static analysis)
generators.py   QSIR → code: Qiskit, Cirq, PennyLane, OpenQASM 2, OpenQASM 3, QSIR JSON
algorithms.py   algorithm library (circuit builders + documentation)
providers/      capability model and adapters (local, IBM Quantum, Amazon Braket)
execute.py      worker entry point: spec → result + environment manifest
```

## 1. QSIR — the intermediate representation

Every circuit in Q-Studio passes through **QSIR v1**: the circuit designer, every parser, every generator, the simulator and every provider adapter. QSIR is JSON:

```json
{
  "schema": "qsir", "version": 1, "name": "bell",
  "num_qubits": 2, "num_clbits": 2, "bit_order": "little",
  "registers": [{"name": "q", "kind": "qubit", "start": 0, "size": 2},
                {"name": "c", "kind": "clbit", "start": 0, "size": 2}],
  "parameters": {"theta": 0.5},
  "operations": [
    {"id": "op1", "gate": "h",  "qubits": [0]},
    {"id": "op2", "gate": "cx", "qubits": [0, 1]},
    {"id": "op3", "gate": "rz", "qubits": [1], "params": ["theta/2"]},
    {"id": "op4", "gate": "measure", "qubits": [0], "clbits": [0]},
    {"id": "op5", "gate": "x", "qubits": [1], "condition": {"clbits": [0], "value": 1}}
  ],
  "metadata": {"source_framework": "qiskit", "opaque": []}
}
```

Rules:

* **Flat indices.** Qubits and classical bits are zero-indexed integers. Registers are named slices, kept so that generated code can recreate the user's register names.
* **Bit order is explicit.** `bit_order: "little"` means classical bit 0 is the right-most character of a result bitstring, the Qiskit/OpenQASM convention. The Cirq and PennyLane generators insert the reordering needed to reproduce the same bitstrings.
* **Parameters** are numbers or symbolic expressions, for example `"theta/2"`, `"pi/4"` or `"2*phi + 0.1"`. They are evaluated by a restricted evaluator that walks the Python AST and allows only numeric literals, `+ - * / **`, unary minus, `pi`/`tau`/`e`, `sin cos tan sqrt exp log`, and bound symbols. `eval` is never used. Free symbols must be bound, through `parameters` or per-run `parameter_bindings`, before simulation.
* **Operations** have stable IDs, so diagnostics and designer selections refer to an operation, not a position. `source_line` links an operation back to the code that produced it.
* **Classical control.** A `condition` applies an operation only if the listed classical bits equal `value`, read as little-endian.
* **Nothing is dropped silently.** Source constructs that cannot be represented are recorded in `metadata.opaque` and in the conversion's `unsupported` list, with line numbers.
* **Content hash.** `content_hash()` is SHA-256 over canonical JSON: sorted keys, normalised parameters, no metadata or source lines. Two semantically identical circuits written in different frameworks get the same hash. Jobs record the hash for provenance.

`validate(circuit)` checks the following, and returns errors and warnings with operation IDs:
- gate names and arity
- qubit and clbit ranges, and duplicate operands
- parameter count and evaluability
- condition bit ranges
- register consistency

`circuit_metrics(circuit)` reports width, depth, gate counts by name and family, two-qubit count, measurement count and whether the circuit is dynamic. `layers()` gives the column layout used by diagrams.

## 2. Gate library

`gates.py` defines each gate's matrix in the textbook computational basis, for example:

$$H = \tfrac{1}{\sqrt2}\begin{pmatrix}1&1\\1&-1\end{pmatrix},\quad R_z(\theta)=\begin{pmatrix}e^{-i\theta/2}&0\\0&e^{i\theta/2}\end{pmatrix},\quad U(\theta,\phi,\lambda)=\begin{pmatrix}\cos\frac\theta2 & -e^{i\lambda}\sin\frac\theta2\\ e^{i\phi}\sin\frac\theta2 & e^{i(\phi+\lambda)}\cos\frac\theta2\end{pmatrix}$$

The supported gates are:
- `id x y z h s sdg t tdg sx sxdg p rx ry rz u`
- `cx cy cz ch swap iswap ecr crx cry crz cp rxx ryy rzz`
- `ccx cswap`

Arbitrary multi-controlled versions come from `controlled()`. Non-unitary instructions are `measure`, `reset` and `barrier`. Matrix tests compare every gate against independent constructions; for example, `CX` is checked as $|0\rangle\langle0|\otimes I + |1\rangle\langle1|\otimes X$ in the little-endian embedding.

## 3. Simulator

### 3.1 Methods

| Method | State | Limit (this deployment) | Used when |
|---|---|---|---|
| `statevector` | $\lvert\psi\rangle\in\mathbb{C}^{2^n}$ | 24 qubits | no gate noise |
| `density_matrix` | $\rho\in\mathbb{C}^{2^n\times 2^n}$ | 12 qubits | gate noise present (auto-selected) |

States are stored as rank-*n* (or rank-2*n*) tensors. A *k*-qubit gate is applied with `tensordot` on the corresponding axes, so the full $2^n\times2^n$ operator is never built. The density-matrix form applies $\rho \mapsto U\rho U^\dagger$ and Kraus channels $\rho\mapsto\sum_k K_k\rho K_k^\dagger$.

The limits are deliberate: memory grows as $16\cdot2^n$ bytes for a statevector and $16\cdot4^n$ for a density matrix. A circuit over the limit is rejected with an explanation, never silently truncated.

### 3.2 Measurement and sampling

* **Static circuits**, where all measurements are terminal and nothing depends on them, are evolved once. The engine then computes the exact outcome distribution over the measured classical bits and draws `shots` samples with a seeded `numpy.random.Generator`. The result contains `probabilities` (exact) and `counts` (sampled), so users can see shot noise against the exact distribution.
* **Dynamic circuits**, with mid-circuit measurement, `reset` or `condition`, are simulated as **per-shot trajectories**. Each shot measures by the Born rule, collapses and renormalises the state, and applies classical feed-forward. The budget is shots × operations ≤ 5 × 10⁶. No exact distribution is reported, and the result says so. **No final state is reported either**, because no single final state exists.
* **Seeds.** Every run records its seed. A random seed is generated and recorded when none is given, so any result can be reproduced exactly with the same engine version.

### 3.3 Noise model

A `NoiseModel` is a set of per-gate, per-qubit probabilities, marked `source: "synthetic"` because it is user-specified and not calibrated to a device:

| Field | Channel | Kraus operators |
|---|---|---|
| `depolarizing_1q` = p | after every 1-qubit gate | $\sqrt{1-p}\,I,\ \sqrt{p/3}\,\{X,Y,Z\}$ |
| `depolarizing_2q` = p | after multi-qubit gates, on each adjacent operand pair | $\sqrt{1-p}\,I\otimes I,\ \sqrt{p/15}\,P_i\otimes P_j$ (15 non-identity Paulis) |
| `bit_flip` = p | after every gate, per operand | $\sqrt{1-p}\,I,\ \sqrt p\,X$ |
| `phase_flip` = p | after every gate, per operand | $\sqrt{1-p}\,I,\ \sqrt p\,Z$ |
| `amplitude_damping` = γ | after every gate, per operand | $\begin{pmatrix}1&0\\0&\sqrt{1-\gamma}\end{pmatrix},\ \begin{pmatrix}0&\sqrt\gamma\\0&0\end{pmatrix}$ |
| `phase_damping` = λ | after every gate, per operand | $\begin{pmatrix}1&0\\0&\sqrt{1-\lambda}\end{pmatrix},\ \begin{pmatrix}0&0\\0&\sqrt\lambda\end{pmatrix}$ |
| `readout_p01`, `readout_p10` | classical flip of sampled bits | $P(1\mid0)$, $P(0\mid1)$, applied to counts only |

Gate noise requires the density-matrix method, which `auto` selects. Asking for `statevector` with gate noise is an error rather than a silently noiseless run. The density-matrix result includes diagnostics: trace, Hermiticity error, minimum eigenvalue (positivity) and purity $\mathrm{Tr}\,\rho^2$. They make numerical problems visible.

## 4. State views (simulator only)

State views are computed **only from simulator states**. The rules:
- For hardware jobs, Q-Studio shows counts, probabilities estimated from counts with Wilson 95 % intervals, and derived observables.
- It never shows a statevector, Bloch sphere or density matrix inferred from counts.
- Tomography is not implemented.
- Every result carries `state_available` and a `state_note` explaining this.

| View | Definition |
|---|---|
| Statevector table | amplitudes $\alpha_x$, $\lvert\alpha_x\rvert^2$, phase $\arg\alpha_x$, for $n \le 12$ |
| Density matrix | $\rho$ (or $\lvert\psi\rangle\langle\psi\rvert$), real/imag/magnitude heatmaps, for $n \le 6$ |
| Bloch vector of qubit *k* | $\vec r = (\mathrm{Tr}\,\rho_k X,\ \mathrm{Tr}\,\rho_k Y,\ \mathrm{Tr}\,\rho_k Z)$ with $\rho_k=\mathrm{Tr}_{\bar k}\,\rho$. Its length $\lvert\vec r\rvert<1$ shows mixedness or entanglement, and the UI says so |
| Q-sphere | basis state $x$ placed at latitude by Hamming weight, sized by $\lvert\alpha_x\rvert^2$, phase relative to the largest-amplitude state (global phase removed), encoded as luminance on the theme's sequential scale (−π dark → +π light; no rainbow map). Exact phases are in the tooltip and the table view |
| Entanglement entropy | $S(\rho_k) = -\mathrm{Tr}\,\rho_k\log_2\rho_k$ for each single-qubit bipartition (qubit *k* versus the rest), for 2–12 qubits. Reported only for **pure** global states, where it is an entanglement measure; for mixed states the result says why it is withheld |
| Concurrence (exactly 2 qubits) | Wootters: $C=\max(0,\lambda_1-\lambda_2-\lambda_3-\lambda_4)$, with $\lambda_i$ the square roots of the eigenvalues of $\rho\tilde\rho$, $\tilde\rho=(Y\otimes Y)\rho^*(Y\otimes Y)$ |
| Negativity / PPT | $\mathcal N = (\lVert\rho^{T_B}\rVert_1-1)/2$. $\mathcal N > 0$ certifies entanglement; for 2×2 and 2×3 systems PPT is also sufficient for separability |
| Mutual information | $I(a{:}b)=S(\rho_a)+S(\rho_b)-S(\rho_{ab})$ for every qubit pair, up to 8 qubits |

## 5. Code → circuit (static conversion)

Parsers never execute user code. They walk the Python AST with a small abstract interpreter (`parsers/pystatic.py`). It understands the following:
- assignments, arithmetic, tuples and lists, `range`, `for` loops with static bounds, simple `if` on static values, and function definitions called with static arguments
- `numpy`/`math` constants and the framework objects being modelled

Anything whose value depends on runtime data becomes `Unresolvable`. The operation is then reported as unsupported with its line number.

| Front-end | Recognised |
|---|---|
| OpenQASM 2 | `qreg/creg`, `qelib1.inc` gates, user `gate` definitions (inlined), `measure`, `reset`, `barrier`, `if(c==n)` |
| OpenQASM 3 | `qubit[n]`/`bit[n]`, `stdgates.inc`, `gate` definitions, `measure` assignment, `reset`, `if (c == n)` / `if (c[i])`. Gate modifiers (`ctrl @`, `inv @`, `pow @`), `def`, loops, `const`/`let`, timing and calibration blocks are reported as outside the supported subset |
| Qiskit | `QuantumCircuit(n, m)` and `QuantumRegister`/`ClassicalRegister`, all gate methods in the library, `measure`/`measure_all`, `reset`, `barrier`, `.c_if`, `with qc.if_test(...)`, `Parameter` symbols; inspection calls (`draw`, `depth`, `count_ops`, …) are ignored |
| Cirq | `LineQubit`/`GridQubit`/`NamedQubit`, `Circuit(...)`/`append`, gate objects and powers (`X**0.5`, `S**-1`, `ZPowGate(exponent=…)`, `XXPowGate`…), `.controlled()`, `measure(key=…)`, symbolic exponents |
| PennyLane | `qml.device`, `@qml.qnode` functions, library ops incl. `qml.adjoint` of S/T/SX, measurements (`probs`, `counts`, `sample`, `expval` of Pauli observables), QNode arguments as circuit parameters |

Unrecognised calls inside a circuit context are reported, never ignored. The only ignored calls are output-only functions such as `print`, `display` and drawing calls.

### Fidelity labels

Every conversion, in either direction, returns exactly one label. It is the *worst* level reached by any construct:

| Label | Meaning | Examples |
|---|---|---|
| `exact` | One-to-one mapping. Same unitary and same measurement semantics | Bell circuit Qiskit → QSIR |
| `equivalent` | Different syntax with provably identical results, possibly up to a global phase. The rewrite is listed under `assumptions` | `barrier` omitted for Cirq; gate rewritten with a library identity; Cirq power gates mapped to QSIR rotations (differ by global phase) |
| `approximate` | Numerically close but not identical (reserved for numeric decompositions; no current path produces it) | — |
| `partial` | Some constructs were dropped. The circuit runs, but it is not the full program | Data-dependent loop in Python; target lacks classical control |
| `unsupported` | No usable circuit | Non-circuit code, pulse-level programs |

`partial` conversions are not executed unless the user explicitly allows it (`allow_partial`), and the job records that.

Round-trip tests in `tests/quantum/test_conversion.py` generate code for every target from a corpus of circuits and parse it back, then compare the following:
- **unitaries** up to global phase, for unitary circuits
- **output distributions**, for measured and dynamic circuits

## 6. Circuit → code

Generators emit idiomatic code written against the Qiskit 1.x, Cirq 1.x and PennyLane 0.3x APIs, plus OpenQASM 2.0, OpenQASM 3.0 and QSIR JSON. They keep register names and parameter symbols, and include measurement handling that reproduces Q-Studio's bit order. Where a target lacks a construct, the generator emits the closest correct alternative and degrades the label. Examples: classical feed-forward in PennyLane uses `qml.cond` with mid-circuit measurements; Cirq has no barrier. The generated code was checked by parsing it back with Q-Studio's own front-ends. It has **not** been executed against the real SDKs in this build (see BUILD_STATUS).

## 7. Algorithm library

Each entry in `algorithms.py` has:
- typed, bounded parameters
- a builder returning QSIR
- an explanation, maths (KaTeX), scope and limitations
- a correctness test

| Algorithm | Verified property (tests) |
|---|---|
| Bell (Φ±, Ψ±) | only the correlated outcomes occur |
| GHZ (n) | only $0^n$ and $1^n$ occur |
| Teleportation | after un-preparing the input on Bob's qubit, it always reads 0 (dynamic circuit, feed-forward) |
| Superdense coding | 2 classical bits decoded with certainty |
| Deutsch–Jozsa | constant vs balanced oracles classified correctly |
| Bernstein–Vazirani | hidden string recovered in one query |
| Simon | hidden period recovered by classical post-processing of the measured strings |
| Grover | success probability equals $\sin^2((2k+1)\theta)$ to 10⁻⁹ |
| QFT | QFT followed by inverse QFT returns the input basis state |
| QPE | an exactly representable phase is recovered exactly |
| Shor (N = 15) | order of *a* found from measurement statistics; factors 3 × 5 recovered classically. This is a compiled demonstration, not a general factoring circuit |
| VQE (H₂, 2-qubit reduced Hamiltonian) | optimised energy within 10⁻⁴ Ha of exact diagonalisation of the same Hamiltonian |
| QAOA (Max-Cut) | ring graph: best cut found, approximation ratio > 0.9 |
| Variational classifier | training loss decreases on a synthetic 2-D dataset (no claim of advantage) |

## 8. Providers

`providers/` defines `Capabilities` per backend: max qubits, native gates, mid-circuit measurement, conditionals, max shots and statevector access. Each adapter declares its `support` level:

| Provider | Support | Notes |
|---|---|---|
| Q-Studio local simulator | `native` | This engine, inside the sandboxed worker |
| IBM Quantum | `adapter` | REST for credential validation, discovery, backend configuration/status, calibration (`properties`), job status, results and cancel; `qiskit-ibm-runtime` (SamplerV2) for ISA submission when installed. Verified with contract fixtures, **not against a live account** |
| Amazon Braket | `adapter` | `boto3`: device discovery and calibration, OpenQASM 3 tasks with `clientToken` idempotency, status with queue position, S3 results, cancel. Same verification status as IBM |
| Azure Quantum, Quantinuum, Rigetti, IonQ, D-Wave, Pasqal, NVIDIA CUDA-Q | `unsupported` | Listed with the route an adapter would take; the UI cannot submit to them |

The local simulator enforces its qubit, shot and method limits before running. For the hardware adapters, the declared capabilities are shown in the UI, and submission requires explicit confirmation (`confirm_hardware`). Hardware preflight rejects circuits without measurements, zero shots, synthetic noise models, arbitrary Python (`native`) and dynamic circuits unless the adapter declares mid-circuit support. Transpilation to a backend ISA is delegated to the provider SDK.

v1.1 capability fields: `result_retrieval`, `calibration_data`, `backend_discovery`, `cost_estimate_source` (`provider` | `rate_card` | `none`), `submission_idempotency` (`provider_token` | `single_submit_guard`), `hybrid_jobs`, `gpu`; providers carry `verified_live`. Unknown stays `null`.

### 8.1 Result contract `qstudio.result/1`

Provider results are normalised by `providers/contract.py` before storage:

* `counts` — integer tallies exactly as reported, re-keyed so classical bit 0 is the right-most character. Validated (bitstrings of one width, non-negative integers). Never rescaled or padded.
* `provider_probabilities` — only when the provider reported probabilities instead of samples (e.g. some simulators). Never converted into counts; `counts` is then `null`.
* `statevector`, `density_matrix`, `probabilities` are always `null` and `state_available` is `false`: hardware state is not observable and is never derived from counts.
* `mapping` — how bits were assigned. Braket reports per-qubit measurements; Q-Studio rebuilds the classical register from the circuit's terminal measurement map (`{clbit: qubit}`) captured at submission. Ambiguous cases (dynamic circuits, a clbit written twice) are refused rather than guessed.
* IBM SamplerV2 results are decoded from the RuntimeEncoder `BitArray` (base64 + zlib NumPy array) or the `samples` hex form; several classical registers are kept per register (`register_counts`).
* `raw_status`, `provider_job_id`, `retrieved_at`, `source` (`hardware` | `provider_simulator`) and secret-free `provider_metadata` keep the result auditable.

### 8.2 Hardware job state machine

See [docs/HARDWARE_PROVIDERS.md](docs/HARDWARE_PROVIDERS.md) and ARCHITECTURE.md §5. Success requires retrieved and validated results; retrieval failures end in `unknown` with `result_state = retrieval_failed` and can be retried without resubmission.

## 8.3 Knowledge Copilot and the engine

Knowledge Copilot reads engine data only: `circuit_metrics`, `validate`, `is_dynamic`, the gate registry, code generators (for export fidelity) and static parsers. It never simulates or executes code to explain it, and its structural notes (Bell/GHZ preparation) are emitted only when the QSIR structure guarantees the pattern from |0…0⟩.

## 9. Execution manifest

Every job result includes the following, so results are traceable and reproducible:
- `environment`: engine name and version, Python, NumPy and SciPy versions, and SDK versions when present
- `circuit_hash`
- `source_hash`, when the job came from code
- `seed`, `method`, `noise`
- the conversion report
