# PrivAgentFlow

Code for our paper, accepted to **Findings of EMNLP 2026**.

A privacy-preserving web-agent framework (internal codename: PrivacyMermaid). An LLM planner decomposes each task into a Mermaid
workflow graph of typed building nodes; the graph is compiled to a LangGraph program and
executed against a WebArena-style browser environment. A node-level memory module learns, from
past executions, which privacy policy (and execution locale: local vs. cloud model) each node
type should use.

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
