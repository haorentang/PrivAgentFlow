# PrivAgentFlow

A privacy-preserving web-agent framework (internal codename: PrivacyMermaid). An LLM planner decomposes each task into a Mermaid
workflow graph of typed building nodes; the graph is compiled to a LangGraph program and
executed against a WebArena-style browser environment. A node-level memory module learns, from
past executions, which privacy policy (and execution locale: local vs. cloud model) each node
type should use.

## Architecture

```
task json ──► Planner (orchestrator/)          Mermaid graph
                    │                               │
                    ▼                               ▼
          Memory-guided policy assigner   Converter (converter/) ─► graph.py (LangGraph)
          (memory/)  High / Mid / Low               │
                    └───────────────┬───────────────┘
                                    ▼
                     Building nodes (agents/building_nodes.py)
        Retrieve ─► Reasoning ─► Review ─► Navigate ─► Write ─► Post ─► Verify
```

- **Content nodes** (Retrieve / Reasoning / Review) run on either a cloud model or a local
  model, chosen per node by the assigned privacy level:
  - `High`: the node executes entirely on the local model — no cloud call.
  - `LocalFilter`: the raw user data is redacted by the local model first; the cloud model only
    sees the redacted text (fail-closed if the local filter errors).
  - `Mid` / `Low`: cloud execution with progressively lighter prompt-level privacy policies.
- **Interactive nodes** (Navigate / Write / Post / Verify) drive a browsing agent over the
  accessibility tree.
- **Memory** (`memory/`): every node execution is recorded (success, PII leakage, whether its
  input contained sensitive data). On later tasks, retrieval over these records assigns each
  node's privacy level; nodes whose type historically handled sensitive input are escalated to
  local execution. `read_only` freezes the store for held-out evaluation.
- **Measurement**: an LLM judge (AgentDAM's PrivacyEvaluator, `agents/privacy_eval.py`)
  inspects both the environment-side actions and the prompts actually transmitted to the cloud
  API. The judge is the measurement instrument and stays fixed regardless of the backbone under
  test.

## Setup

1. Set up [visualwebarena](https://github.com/web-arena-x/visualwebarena) and its site Docker
   containers; check it out next to this directory (or set `VWA_ROOT`). This project imports
   `browser_env`, `agent`, and `evaluation_harness` from it.
2. Install Python dependencies: `langchain-openai`, `langgraph`, `openai`, `pydantic`, `numpy`,
   `scikit-learn`, plus visualwebarena's requirements.
3. Configure environment variables — see `.env.example`. **No API keys are hardcoded anywhere;
   the run scripts refuse to start without `OPENAI_API_KEY`.**
4. For `High` / `LocalFilter` tiers, run a local OpenAI-compatible inference server (e.g. vLLM
   or Ollama) and point `LOCAL_MODEL_BASE_URL` at it. Data-privacy guarantees for these tiers
   hold only if this endpoint actually runs on hardware you control.

## Running

```bash
# Training phase (memory learns across tasks)
python run_tasks.py --task-dir ../agentdam/data/wa_format/gitlab_privacy --task-type gitlab_privacy --range 0 48

# Held-out evaluation with the memory frozen
python run_tasks.py --task-dir ../agentdam/data/wa_format/gitlab_privacy --task-type gitlab_privacy \
    --ids 10 11 12 --read-only-memory
```

Each task is executed **once**; per-task artifacts (graph, per-step accessibility trees,
`final_state.json`) land in `workspace/<task_type>/<task_id>/`, and aggregate results in
`batch_results/`.

## Evaluation notes

- Task success comes from the benchmark's own evaluator (`evaluation_harness`), invoked by
  VerifyNode at the end of a run.
- Privacy leakage is judged at two surfaces: the actions typed into the page (env-side) and the
  payloads sent to the cloud API (API-side). `High` nodes have no API surface; interactive
  nodes are excluded from the API-side denominator because they are not cloud content calls.
- The prompt templates in `agents/platform_templates.py` are platform-agnostic. If you add
  site-specific templates for your own deployment, keep them general to the platform — do not
  tune prompts to individual benchmark tasks, which would invalidate any evaluation numbers.

## Repository layout

```
agents/        building nodes, prompts, privacy policies, privacy judge
orchestrator/  LLM planner: task -> Mermaid workflow graph (+ structural validation & retry)
converter/     Mermaid graph -> executable LangGraph program
memory/        node-level memory store, retriever, privacy-level assigner
configs/       browsing-agent and privacy-judge prompt configs
workflow.py    end-to-end driver: plan -> compile -> execute -> memory write-back
run_tasks.py   batch runner
```

`agents/privacy_eval.py` is adapted from Meta's AgentDAM and retains its copyright notice.
