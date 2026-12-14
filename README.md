# PrivAgentFlow

Code for our paper "PrivAgentFlow: Agentic Workflow for Automating Privacy Preservation in Web Agents", accepted to **Findings of EMNLP 2026**.

**Paper:** https://aclanthology.org/2026.findings-emnlp.1620/

**Author homepage:** https://haorentang.github.io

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
