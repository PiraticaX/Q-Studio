# Algorithm qualification — 16 December 2026

All 24 existing registry IDs are preserved. A complete algorithm workflow is distinct from its circuit preview. A scientifically valid small demonstration is not a general-purpose industrial solver.

| ID | Execution | Actual computation / scope |
|---|---|---|
| `bell` | quantum | Prepare and measure one of the four maximally entangled Bell states. |
| `ghz` | quantum | n-qubit Greenberger–Horne–Zeilinger state. |
| `teleportation` | quantum | Teleport an arbitrary single-qubit state using a Bell pair, two classical bits and feed-forward. |
| `superdense` | quantum | Send two classical bits with one qubit and shared entanglement. |
| `deutsch_jozsa` | quantum | Decide whether an oracle is constant or balanced with one query. |
| `bernstein_vazirani` | quantum | Recover a hidden bitstring s from f(x) = s·x with one query. |
| `simon` | quantum | Find the period s of a 2-to-1 function f(x) = f(x ⊕ s). |
| `grover` | quantum | Amplitude amplification for one marked item among 2^n. |
| `qft` | quantum | Apply the QFT to a computational basis state. |
| `qpe` | quantum | Estimate φ for U = P(2πφ) acting on its eigenstate |1⟩. |
| `shor15` | quantum | Order finding for a·x mod 15 followed by classical factor extraction. |
| `vqe` | hybrid | Minimise ⟨H⟩ for the two-qubit H₂ Hamiltonian. |
| `qaoa` | hybrid | Approximate Max-Cut on a small graph. |
| `qml_classifier` | hybrid | Two-qubit hybrid classifier trained with parameter-shift gradients. |
| `weighted_qaoa` | hybrid | QAOA for Max-Cut with non-negative edge weights. |
| `portfolio_optimization` | classical | Solve a small mean-variance binary portfolio QUBO. |
| `esol_solubility` | quantum | Compare six-qubit and classical kernel predictions on measured molecular solubility. |
| `portfolio_nikkei225` | quantum | Rebalance a historical 225-asset portfolio and compare simulator samples with a full-universe classical bound. |
| `h2_vqe` | hybrid | Variational ground-state estimate for the documented two-qubit H₂ Hamiltonian. |
| `lih_vqe` | hybrid | VQE for a reproducible four-qubit LiH active-space Hamiltonian. |
| `quantum_kernel_classifier` | hybrid | Fidelity-kernel classifier using an explicit two-qubit feature map. |
| `quantum_autoencoder` | hybrid | Train a small circuit to minimise the trash-qubit population. |
| `simulated_annealing` | classical | Classical Metropolis baseline for the same weighted cut objective. |
| `classical_neural_network` | classical | Train a nonlinear multilayer perceptron and evaluate held-out predictions. |

## Repairs

- Quantum kernel: real feature-map preview matches the actual training feature state. Exact overlaps, regularised solve, held-out labels/scores and full Gram matrix are recorded. Kernel display is capped to 64 samples; JSON retains the full matrix.
- Neural baseline: a nonlinear tanh hidden layer and sigmoid output are trained with binary cross-entropy and backpropagation. Predictions can be independently reconstructed from recorded weights and biases. Uses the same seeded synthetic train/test split as QML. Up to 10,000 synthetic samples and 128 hidden units; these controls do not imply arbitrary imported datasets.
- Annealing: seeded Metropolis updates with a geometric cooling schedule that reaches both endpoints, rejects an increasing schedule, and records current/best objectives. Custom nonnegative weighted edges are accepted. The best observed solution is not certified globally optimal.
- Autoencoder: a nonzero initial trash population is reduced over a synthetic training ensemble and evaluated on held-out states in that known compressible family. The fixed disentangling structure is explicit, not learned general compression.
- ESOL: existing real benchmark preserved: checksum-validated measured data, train-only scaling, molecular-family holdout, matched classical and quantum kernel regressors, per-molecule results and MAE/RMSE. No claim of drug efficacy or quantum advantage.
- Results UI now handles neural, kernel, annealing and autoencoder payloads separately. Previous saved result shapes remain readable.
- Classical circuit exports are marked compatibility previews. Complete loops run via the existing algorithm job path.

## Limits requiring scientific review

- Shor remains the existing compiled N=15 demonstration, not arbitrary factoring.
- LiH remains executable against its declared finite coefficient matrix, but coefficient provenance, geometry, orbital selection and mapping are unverified. This is disclosed in the catalogue and new result metadata. It must not be treated as a qualified physical LiH energy prediction.
- Synthetic classification tasks remain labelled synthetic. These algorithms do real computation; dataset size alone is not evidence of practical utility.
- No global optimality, quantum advantage or universal model correctness is claimed.

## Verification

- Mathematical tests independently recompute kernel overlaps/PSD and predictions, neural predictions from saved parameters, annealing objective and schedule, and autoencoder held-out population.
- All legacy quantum, conversion, simulator, worker and knowledge unit tests are included in the regression run.
- Desktop research-qualification.cjs exercises all registered algorithms through actual API/worker execution, opens their result views, and can run local Qwen circuit generation and conversation persistence.
- Windows cross-build does not substitute for executing the installer on a Windows x64 runner.
