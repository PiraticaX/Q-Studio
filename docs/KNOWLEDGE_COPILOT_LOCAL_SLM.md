# On-device Knowledge Copilot

## Current instruction-model implementation

Cross-tab model imports and removal use an exclusive Web Lock for each account. Inference uses one non-queued origin-wide Web Lock. Model revisions cancel active work and invalidate work that was reading weights when a settings change occurred. Settings listens for revision events across tabs. Browsers without Web Locks retain deterministic answers.

Factual tests now include reversed actor/object relationships, changed qubit roles, omitted charge warnings, inequalities and negation. Ordered factual tokens must remain identical for a rewrite to pass. This rejects many legitimate paraphrases as well as unsafe ones. Unrestricted factual paraphrasing remains an unresolved release requirement. Passing the small regression corpus does not establish general semantic validity.

Rewrites now pass conservative surface validation before display. Changes to numbers, selected uncertainty/status qualifiers, new technical words, markup and links are rejected. Rejection retains the original verified explanation. Passing these checks does not establish semantic equivalence or factual completeness. The generated text therefore keeps its draft label.

The installed neural model can be disabled without removing weights. Disabling or removing it signals active inference to terminate. Imports enforce the selected model's exact byte size and checksum before storage. Cached weights carry the expected checksum version to prevent obsolete prototype models from loading under the instruction runtime.

Outstanding qualification includes relation inversions with unchanged vocabulary, changed units outside the current checks, omission of important facts, prompt-injection stress cases, simultaneous imports/removal across tabs and browser-specific storage failures.

The current importer accepts SmolLM2-135M-Instruct Q4_K_M, 105,454,432 bytes, SHA-256 `2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d`. Its [upstream model card](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) and [quantization card](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) declare Apache-2.0. Weights are kept outside the release bundle in ignored qualification storage.

Inference uses a locally served WebAssembly runtime in a dedicated worker. The model rewrites the authorized response summary with a depth-dependent output bound (140/220/300 tokens), a 2,048- or 4,096-token context and a 60-second worker lifetime. The UI labels the generated wording as a draft and retains the verified answer and citations beside it. Automated semantic verification and broad factual-quality evaluation remain incomplete.

## Reasoning depth and larger local models

The local worker now supports a genuine chat mode plus the existing evidence rewrite mode. Chat accepts the last eight turns, corrects likely typos through the instruction model, and can answer general questions without contacting a server. The worker supports `fast`, `balanced` (the default) and `deep` reasoning depth for source-grounded rewrites. The deeper prompt asks the model to inventory claims, numbers, units, qualifiers, limitations and subject/object relationships before producing a rewrite; it never exposes that internal checklist and the existing factual validator remains authoritative. `deep` uses a 4,096-token context and a larger output budget, so it is slower and uses more memory.

The qualified catalog includes the Apache-2.0 `Qwen2.5-0.5B-Instruct Q4_K_M` GGUF (491,400,032 bytes; SHA-256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`) alongside the original SmolLM2-135M baseline. The file is published by [Qwen on Hugging Face](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF); operators must obtain it from that source, verify the exact checksum, and import it under Settings → Privacy & data. The 1B slot remains disabled until its license, exact GGUF, checksum, memory use, latency and factual evaluation are recorded. Arbitrary GGUF files are still rejected.

The stories260K and statistical scoring descriptions below record the earlier prototype. The GGUF importer now accepts the instruction model above. Existing prototype cached weights should be removed and replaced through Settings before testing.

## Imported models

Settings → Privacy & data accepts the bundled English statistical phrasing JSON and a checksum-qualified stories260K GGUF. Import persists on the device, scoped by account. Removal clears the stored model. The JSON model is downloadable from the application and reproducibly generated with `python scripts/train-copilot-model.py`.

GGUF execution uses the pinned wllama 2.3.7 runtime and locally served WebAssembly. A dedicated worker scores three possible introductory phrases using actual token probabilities. The verified summary is retained verbatim after the selected introduction. This is constrained phrase scoring. Full natural-language rewriting remains unfinished.

The qualified test weights are 1,185,376 bytes with SHA-256 `270cba1bd5109f42d03350f60406024560464db173c0e387d91f0426d3bd256d`. The approved inbound test download is stored under ignored `var/qualification/stories260K.gguf`. Model redistribution licensing still needs verification before including those weights in a release package.

To run real-weight acceptance, set `QSTUDIO_TEST_GGUF` to the local weights and `TEST_ADMIN_DATABASE_URL` to a disposable PostgreSQL cluster, then run `pytest tests/e2e/test_knowledge_copilot_e2e.py`. The import journey blocks external browser requests, verifies the neural result label and evidence, removes both models and reloads to check removal.

Inference has a 12-second worker lifetime bound. The current GGUF importer accepts only the small checksum-qualified fixture. Larger instruction models, general GGUF import, model-specific license metadata, language-quality evaluation, cross-browser qualification and multi-tab scheduling remain release work.

Open Settings → Privacy & data to enable suggested reading on a browser profile with a locally installed model exposed through the LanguageModel API. The setting applies to the signed-in account on this browser. Disable it in the same panel. Model installation, hardware eligibility and removal are managed by the browser.

Q-Studio first retrieves an authorized answer through its normal API. For a verified answer, the browser may pass the question and up to six article titles and summaries to one local inference session. Only an integer selecting a supplied article can reach the UI. The original answer, evidence and limitations remain visible. The model has no action tools. Missing models, invalid selections and rejected requests leave the original answer available. The application requests cancellation after eight seconds and destroys each completed session.

CI exercises the opt-in, article selection and invalid output with a browser contract double. For release qualification, record the browser version, device, installed model version where exposed, latency and memory consumption on a supported device. Disable networking after loading a fixture answer and verify the local selection still succeeds. A successful contract test does not certify real-device inference.
