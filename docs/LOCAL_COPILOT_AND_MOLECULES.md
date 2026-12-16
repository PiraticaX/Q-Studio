# Local Copilot and molecule views

Implementation and local qualification record, 15 December 2026.

## Using the app

Open a completed or failed run under a project's Runs page and choose **Q-Studio Copilot**. This opens the same component as the sidebar's **Q-Studio Copilot** page. The sidebar page also allows choosing a project and run. The **Open Copilot** panel stays available alongside every workspace page, including a running experiment. A user/workspace-scoped session keeps conversation and draft input across navigation. Run and editor context refresh separately; previous messages may describe earlier runs. **Clear chat** removes the session conversation. Inference continues across route changes and stops only through **Stop answer** or application exit.

In **Manage models**, select **Download** for Qwen 3.5 4B. The first download obtains the pinned GGUF and a checksum-verified llama.cpp runtime. It requires internet access and several GB of storage. **Import GGUF** copies and verifies the exact supported file from the local disk. Import works disconnected after the runtime has been installed. The packaged app contains no model weights. Model files live in the Electron user-data folder under `copilot-models`.

After installation, inference uses a private loopback server with an ephemeral authentication key and the runtime's offline option. The app sends the selected run's compact evidence to that local process. No external AI endpoint is used. Stop an answer before selecting or removing its model. **Cancel download** also cancels an import. Model operations and busy state are shared by the main process and reflected when opening another view.

For geometry, open a project in **Code**, upload an XYZ, SMI or SMILES file using the existing upload control, then expand **Link molecule files to this run**. Select up to eight files and execute the source. Open the resulting run and select **Molecule**. File edits later leave that run's structure snapshot intact. A rerun uses the original snapshot. A new run can link the edited file.

The tab appears only when a linked structure passes display validation or the result contains trustworthy built-in chemistry metadata. An ordinary Bell run has no Molecule tab. The ESOL benchmark provides its held-out compound structures, measured solubility, classical predictions and quantum predictions. A compound button in its table opens the matching structure. Valid SMILES is drawn in 2D locally. XYZ provides a rotatable atom-only coordinate view, keyboard buttons, zoom, reset, and a coordinate table. XYZ coordinates use Å. No bonds, binding poses or stability claims are inferred.

H₂ results include the documented 0.735 Å geometry and associated electronic energy. The existing LiH coefficient model lacks an explicitly recorded geometry, so its result keeps its existing energy presentation. Researchers can explicitly link their own recorded geometry. A single-molecule feature-map demonstration has no solubility prediction.

## Pinned artifacts

Both model entries carry Apache-2.0 metadata. Retain their upstream notices when redistributing weights. The upstream llama.cpp archive includes its LICENSE. SmilesDrawer is pinned to 2.4.2 with its dependency notices retained through the frontend's linked legal comments and dependency lockfile.

| Artifact | Revision or version | Bytes | SHA-256 |
|---|---|---:|---|
| Qwen3.5-4B-Q4_K_M.gguf | ggml-org/Qwen3.5-4B-GGUF, 8d43d974efc48399cb58957ad49c8b26bf5a109c | 3,032,091,584 | 217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14 |
| gpt-oss-20b-MXFP4.gguf | ggml-org/gpt-oss-20b-GGUF, 41e8a94d15d62070b36cf4553a0250717ecf46b8 | 12,109,566,624 | 27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901 |
| llama-b13267-bin-macos-arm64.tar.gz | llama.cpp b13267 | bounded download | 8823f4d9c70b8e69e51c86d361a7050bfa9a2b04d5ea2565f43e1757c8833a47 |
| llama-b13267-bin-win-cpu-x64.zip | llama.cpp b13267 | bounded download | d1ece60cfb215e689e3e75bbfafd9e12f32a063d293e1a8b319710325bc30d01 |

Exact download URLs are in `apps/desktop/local-models.json` and `local-models.cjs`. Qwen's configured minimum is 8 GiB device RAM. The real inference tests ran on an 8 GiB Apple Silicon Mac. This proves the recorded test workload on that machine. Concurrent research jobs and larger contexts can need more memory.

Optional gpt-oss requires at least 24 GiB device RAM in the manager. Its adapter and model pin are implemented, but its actual inference and its memory requirement remain unqualified. Windows x64 has a pinned CPU runtime option. Native Windows execution, model loading and installer qualification remain pending. Intel Mac and Linux have no runtime download entry.

Model and runtime pin sources are the upstream [Qwen conversion](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/tree/8d43d974efc48399cb58957ad49c8b26bf5a109c), [gpt-oss conversion](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/tree/41e8a94d15d62070b36cf4553a0250717ecf46b8), and [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b13267).

## Answer validation and limits

The model receives bounded question-relevant evidence from the selected run. Imported strings and logs are data. The Copilot has no tool-execution interface. The reply is parsed as text and evidence IDs, rendered as React text, and checked for valid references and numerical literals against its cited records. A missing source benchmark cannot support a conclusion that the optimum was reached or missed. Invalid replies get one focused retry. If validation still fails, the UI displays the applicable saved facts.

These checks do not prove every sentence semantically correct. Users should inspect the linked records, especially on questions outside the qualified examples. General educational answers have no selected run evidence and receive no run-fact guarantee. Reasoning traces are excluded from the displayed answer.

Real Qwen qualification used the supplied citral export plus reproducible circuit, benchmark and failure fixtures.

| Question | Observed result |
|---|---|
| Misspelled Bell shot question | Correctly answered 128 shots in the native app. |
| Citral counts and solubility | Correctly explained 144/1,024, 14.06% sampled, 14.37% ideal, and the absent solubility prediction. |
| Portfolio optimum without a benchmark | The model sometimes asserted an unconfirmed failure to reach the optimum. Validation rejected the conclusion. The UI falls back to the saved fact that optimality is unknown. |
| False premise about ESOL advantage | Corrected the premise with the lower classical MAE and RMSE. |
| Qubit 1 gate and measurement | Identified CX and measurement to c1. |
| Missing theta failure | Explained the recorded missing parameter. |
| Worker stopped without a recorded cause | Kept memory exhaustion unconfirmed. |

The portfolio case remains a neural factual-evaluation failure with a safe application fallback. This version makes no universal factual-accuracy claim.

## Regression and qualification commands

Run from the repository root with development dependencies installed.

```bash
python -m pytest -q tests/quantum tests/worker
node --test apps/desktop/*.test.cjs
node --test apps/web/run-evidence.test.mjs
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
```

API integration tests require a disposable local PostgreSQL admin URL in `TEST_ADMIN_DATABASE_URL`. The fixture creates and drops its own test database.

```bash
python -m pytest -q tests/api
```

The full API run passed 76 tests with two existing optional-PQC-provider skips. Quantum and worker regression tests passed 118 tests. The model-manager tests cover corrupt weights, insufficient memory, absent models, removal and invalid IDs. A separate real-model qualification covers import, import cancellation, answer cancellation, restart and removal.

With the pinned GGUF, extracted runtime and locally supplied citral JSON export, run the optional real-model evaluation.

```bash
node apps/desktop/copilot-evaluate.cjs /path/Qwen3.5-4B-Q4_K_M.gguf /path/llama-b13267 /path/citral-export.json
```

It copies the model into a temporary private profile, checks its checksum, exercises inference and deletes that profile. Allow several GB of temporary storage. It reports each neural answer and any safe fallback separately.

For macOS app qualification, point `QSTUDIO_TEST_APP` to the candidate application's executable, then supply the pinned model and extracted runtime.

```bash
QSTUDIO_TEST_APP="/path/Q-Studio.app/Contents/MacOS/Q-Studio" node apps/desktop/copilot-smoke.cjs /path/Qwen3.5-4B-Q4_K_M.gguf /path/llama-b13267
```

The rebuilt macOS arm64 candidate passed this smoke test on 15 December 2026. The smoke test uses a new local research profile, executes real Bell jobs, checks malformed XYZ, the conditional tab, immutable geometry, rotation, SMILES drawing, linking through the Code UI, a real model answer and context reset. The test blocks external renderer requests. The inference server uses its offline switch.

The ESOL browser test exercised the reusable project ZIP, offline benchmark, 497 test compounds, molecule view, export and rerun. The portfolio browser regression exercised its reusable Nikkei project ZIP, benchmark, export and rerun. Existing login tests ran in the local API suite. That suite found and verified a fix for an existing OTP token-ID alias collision that allowed reuse.

## Release status

All implementation changes are local on the existing main checkout. Deployment and Git push are pending. The internal macOS app requires installation of the newly rebuilt candidate to expose this implementation in an already installed copy. Its candidate DMG is for local qualification. Public signing and notarization remain release requirements. An earlier packaging attempt encountered ambiguous development certificates, so local packaging used the internal signing override.

Windows and optional gpt-oss need native qualification before release. The existing ZIP project import imports files and circuits. Re-imported files can be explicitly linked to new runs. It does not recreate historical run records and their associations in a new workspace. Original exports retain their run snapshots.

The final build and TypeScript check also passed from the existing repository after synchronization. The local changes are uncommitted. Dependency audit reports the existing low-severity KaTeX trust-restriction advisory GHSA-238p-pmpm-9mq7. Resolving it requires a separately tested KaTeX upgrade.

## Session and circuit design update — 16 December 2026

The four-sentence rewrite limit is removed. The local runtime permits up to 4,096 output tokens with a 16,384-token context; actual answer length and quality depend on the model and device. Recent conversation is bounded to fit context and the full visible session is kept locally in memory/session storage. This is not unlimited memory. Up to twelve recent messages are supplied, each bounded to 2,400 characters, within a shared history budget. Long answers require more memory/time and run concurrently with local experiments.

Ask for a circuit in Qiskit or supported OpenQASM. Fenced drafts have **Copy code** and **Validate circuit** actions. Validation uses Q-Studio's existing static converter or QSIR validator and never executes the answer automatically. A successful syntax/structure check does not prove the circuit solves the intended scientific problem. Paste into a project source file or the Designer's code importer, review, and run normally.

Run-factual numeric/reference checks are retained for long answers. Design requests may introduce new proposed parameters and are explicitly unexecuted drafts. These automated checks cannot establish semantic truth. A small local model can misunderstand a question, make reasoning errors, or require a follow-up. Stop/cancellation and model management remain local, with no external AI API.

Uncheck **Use current run or editor context** for general educational chat. The selected run is then excluded from the next answer; the conversation remains available. Re-enable it to ground an answer in the current run.

The local runtime uses a JSON response schema so code blocks remain parseable and evidence-reference IDs are restricted to the supplied records. Schema constraints enforce response shape, not scientific correctness. See upstream [llama.cpp structured-output tests](https://github.com/ggml-org/llama.cpp/blob/master/scripts/server-test-structured.py).
