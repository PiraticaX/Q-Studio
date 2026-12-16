# Q-Studio Desktop 1.1.1 — Research workflows and local Copilot

Qualified locally on 16 December 2026. No deployment was performed.

## What changed

All 24 algorithm IDs remain available. The nonlinear neural baseline trains a hidden-layer MLP with held-out predictions and reproducible model parameters. The fidelity-kernel preview now matches the actual feature-map state and includes a full kernel and prediction records. Annealing reaches its geometric temperature endpoints, accepts custom weighted graphs, and records current/best objectives. Autoencoder training has a nonzero initial loss and held-out ensemble evaluation. ESOL retains its measured benchmark, fixed input hashes, train-only preprocessing and classical comparison.

Results views now handle each workflow separately, including old saved payloads. Cloned iterative algorithms include qstudio.algorithm.json and a Run library workflow action; running the generated source preview is explicitly distinguished from training/optimisation. Synthetic classifiers use the same generator; fair comparisons require matching dataset, sample count, split/seed and evaluation protocol. Different defaults are not automatically an apples-to-apples benchmark.

Copilot provides a persistent workspace side panel, session conversation and draft retention, current editor/run context, live background run polling, general chat, and circuit drafts with Copy code and Validate circuit. Inference runs locally through the checksum-pinned Qwen model/runtime. Answers can be substantially longer than the prior four-sentence limit, within a 4096-output-token and 16384-context-token ceiling. Context/history remains bounded. A response schema constrains answer shape and evidence IDs; factual numeric checks and visible entanglement caveats remain independent of the model.

## Verified

- 145 quantum, worker and knowledge tests passed.
- 76 API integration tests passed against a disposable PostgreSQL cluster; two optional PQC-provider tests skipped because that provider is absent.
- 9 JavaScript/runtime/evidence/session tests passed.
- TypeScript typecheck and production frontend build passed.
- All 24 algorithms completed through the actual Desktop worker and opened their results views without page errors, including ESOL and the 225-asset benchmark with real imported inputs.
- A cloned neural project submitted its complete algorithm workflow through the project editor.
- Actual Qwen 3.5 4B inference generated runnable GHZ code and detailed explanations; route navigation retained the conversation. The final packaged app separately generated a draft, validated it, and answered a new follow-up about the previously designed GHZ circuit.
- The final generated circuit was independently simulated: three qubits, exact probabilities 000=0.5 and 111=0.5, and 4096 seeded shots confined to those outcomes.
- The final Mac package passed two launches, offline simulation, result export and research-data persistence across restart.
- The final Mac panel/general-chat selection survived navigation.
- The Mac DMG checksum and Windows NSIS archive integrity passed; copied installer SHA-256 values match their local build originals.
- A local download-page preview served both installers with verified checksums. The public site was not changed.

## Remaining limits

These are unsigned internal builds. The Mac export is Apple Silicon; signing/notarisation remains pending. The Windows x64 installer was cross-built and its archive checked on this Mac; native Windows installation, inference and uninstall qualification must still run on Windows x64. Do not label it production-qualified on the basis of cross-building.

The LiH legacy coefficient table lacks a verified physical electronic-structure derivation. Its finite-Hamiltonian calculation runs, and this limitation is now visible, but its numbers must not be presented as a qualified physical LiH energy. Shor remains the documented compiled N=15 demonstration. Other bounded demonstrations remain labelled; larger parameter limits do not establish industrial utility or quantum advantage.

A local 4B model can make scientific and reasoning mistakes. Static circuit validation checks supported syntax and structure, not the intended objective or scientific correctness. An observed erroneous entanglement suggestion prompted stronger instructions and independent visible caveats; the final packaged test correctly stated that computational-basis counts alone do not certify entanglement. No universal answer-accuracy guarantee is made.

Model weights are not bundled. Existing user data and model installations were preserved. Large contexts and concurrent work can require more RAM/time than the minimum device specification.

## Files

- mac/Q-Studio-1.1.1-arm64.dmg
- windows/Q-Studio-1.1.1-windows-x64-setup.exe
- SHA256SUMS.json
- ALGORITHM_QUALIFICATION.md
- LOCAL_COPILOT_AND_MOLECULES.md
- SOURCE_FILES_SHA256.json
