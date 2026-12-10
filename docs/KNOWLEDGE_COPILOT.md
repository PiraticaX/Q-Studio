# Knowledge Copilot — user guide

**Knowledge Copilot** gives contextual guidance from verified Q-Studio knowledge and your selected work.
It is a structured knowledge assistant, not a chatbot.

* The Q-Studio server composes answers from its local documentation index and authorized records.
  Supported browsers can optionally use an already installed on-device model to select a cited
  reading under Settings → Privacy & data. See [on-device setup](KNOWLEDGE_COPILOT_LOCAL_SLM.md).
* It answers only from version-controlled Q-Studio articles and from data you are allowed to see
  (circuits, runs, results, conversion reports, provider capability data).
* It never executes code, submits or retries jobs, changes settings, budgets, roles or credentials,
  and never returns provider secrets.
* When it lacks verified information it says: *"Q-Studio does not have enough verified information
  to answer this."* and offers supported actions.

## Where to find it

* **Knowledge Copilot** in the sidebar (`/app/copilot`): pick a project and a circuit, run or source
  file, then use the action chips or type a question. Without a selection it searches documentation.
* **Knowledge** / **Knowledge Copilot** buttons on the circuit designer, run pages, the hardware page
  (per backend: *Explain*) and the experiment registry open the same tool with the item preselected.

## What it can do

| Action | Uses | Evidence label |
|---|---|---|
| Explain circuit | QSIR metrics, gate registry, structural patterns (Bell/GHZ only when the structure supports them), code-generation fidelity per export target, local limits | Verified from QSIR / gate registry |
| Explain selected gate | the selected operation in a saved circuit | Verified from the gate registry |
| Explain diagnostics | static parsing of a source file, a run's conversion report, or code-generation warnings | Verified from static analysis |
| Diagnose a run | job record, timeline events, result-collection attempts, error catalogue | Verified from job timeline / error catalogue |
| Explain results | stored counts (with 95% Wilson intervals), exact simulator probabilities, presence of state data | Verified from the stored result |
| Compare runs | the comparison report (same circuit and register width only; no winner) | Verified from the stored result |
| Check backend compatibility | adapter capabilities, stored backend snapshots, plan and role | Verified from provider capability data |
| Algorithm templates | the Algorithm library | Verified from Q-Studio documentation |
| Documentation search | PostgreSQL full-text search over `knowledge/` | Verified from Q-Studio documentation |

Typed questions are matched against a fixed vocabulary (for example *Explain this circuit*, *Why did
this job fail?*, *Explain worker_lost*, *Can this circuit run on IBM?*, *How do I export this result?*,
*Show Grover templates*, *Compare these runs*). Anything else becomes a documentation search; if that
finds nothing, Copilot says so.

## Scientific limitations

* Hardware results contain measurement outcomes only. Copilot never infers a state, state fidelity or
  Bloch vectors from counts.
* Noise models are synthetic; Copilot labels noisy simulations accordingly.
* "Retry is safe" guidance comes from the error catalogue; for hardware it always states whether a new
  submission could create a provider charge, and Q-Studio never retries hardware automatically.

## Search behaviour

Queries use `websearch_to_tsquery` (quoted phrases, `OR`, `-word`) over a weighted index: title,
aliases, tags and keywords (A), summary (B), body (C). Exact alias, slug or keyword/error-code matches
are boosted. If nothing matches every word, a prefix search is tried and the answer is marked
*partial*; it must still contain at least half of the meaningful words.

## Privacy

Only identifiers of the selected items are sent to the Q-Studio server, which checks access before
reading anything. Your question text is not stored or logged. Feedback (helpful / not helpful) stores
only the answer type and article. Usage statistics are aggregated per day and intent with no user,
workspace or project identifiers.

## Legacy conversations

Conversations from the former external AI Copilot are kept read-only under *Legacy conversations*,
visible only to you, and are not used by Knowledge Copilot. You can delete them per project.
