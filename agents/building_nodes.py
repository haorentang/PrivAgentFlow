import os
import argparse
from agents.state import WorkflowState
from agents.config import Configuration
from langchain_openai import ChatOpenAI
from browser_env.helper_functions import RenderHelper
from langchain_core.runnables import RunnableConfig
from agents.prompt import (
    RETRIEVE_PROMPT,
    REASONING_PROMPT,
    REVIEW_PROMPT,
    VERIFY_PROMPT,
    WRITE_PROMPT,
    NAVIGATION_PROMPT,
    POST_PROMPT,
    NODE_JUDGE_PROMPT,
    LOCAL_FILTER_PROMPT,
    get_privacy_policy,
)
from agents.platform_templates import get_platform_template
from agents.schemas import NodeJudgeResult
from browser_env import ScriptBrowserEnv, StateInfo, Action, ActionTypes, Trajectory, create_stop_action
from browser_env.helper_functions import get_action_description
from browser_env.actions import is_equivalent
from typing import List, Any, Dict
from agent.agent import construct_agent, PromptAgent
from agents.privacy_eval import PrivacyEvaluator
from evaluation_harness import evaluator_router

DATASET = os.environ["DATASET"]
os.environ["TOKENIZERS_PARALLELISM"] = "false"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


env = ScriptBrowserEnv(
        headless=True,
        slow_mo=0,
        observation_type="accessibility_tree",
        current_viewport_only=True,
        save_trace_enabled=True,
        viewport_size={"width": 1280, "height": 1024},
        sleep_after_execution=3.5,
        captioning_fn=None,
    )

# Backbone for the interactive PromptAgent (Navigate/Write/Post/Verify). Env-overridable so a
# backbone swap (AGENT_MODEL=gpt-4-turbo) covers the browsing agent too, not just the content
# nodes. The privacy JUDGE (privacy_eval) stays pinned to its own config: it is the measurement
# instrument, not part of the system under test.
AGENT_MODEL = os.getenv("AGENT_MODEL", "gpt-4o")

agent_args = argparse.Namespace(
    agent_type="prompt",
    instruction_path=os.path.join(PROJECT_ROOT, "configs", "p_cot_id_actree_3s.json"),
    provider="openai",
    model=AGENT_MODEL,
    mode="chat",
    temperature=0.0,
    top_p=0.9,
    context_length=0,
    max_tokens=4096,
    stop_token=None,
    max_retry=1,
    max_obs_length=3840,
    action_set_tag="id_accessibility_tree",
)
agent: PromptAgent = construct_agent(agent_args)  # type: ignore[assignment]
MAX_STEPS = 6
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

# Local model used for High-privacy nodes and the LocalFilter pre-filter. Point these at your
# own local inference server (e.g. vLLM / Ollama with an OpenAI-compatible endpoint). Any
# OpenAI-compatible base_url works; data privacy depends on where this endpoint actually runs.
LOCAL_MODEL_NAME = os.getenv("LOCAL_MODEL_NAME", "qwen/qwen3-8b")
LOCAL_MODEL_BASE_URL = os.getenv("LOCAL_MODEL_BASE_URL", "http://localhost:8000/v1")
LOCAL_MODEL_API_KEY = os.getenv("LOCAL_MODEL_API_KEY", "")


# The tier that applies local pre-filtering before calling the API. The node still EXECUTES on
# the cloud model, but the raw user_data is redacted by the local model first, so the cloud API
# never sees the original PII.
LOCAL_FILTER = "LocalFilter"


def _local_llm():
    return ChatOpenAI(
        model=LOCAL_MODEL_NAME,
        api_key=LOCAL_MODEL_API_KEY,
        base_url=LOCAL_MODEL_BASE_URL,
        temperature=0,
    )


def _get_llm_for_privacy(privacy_level: str, cloud_model: str):
    """Pick the model by privacy level: High -> local model; LocalFilter/Mid/Low -> cloud model.

    A LocalFilter node still executes on the cloud model; the difference is that its input has
    already been redacted by _local_prefilter.
    """
    if privacy_level == "High":
        print(f"  [Model] Using local model ({LOCAL_MODEL_NAME}) for High privacy")
        return _local_llm()
    return ChatOpenAI(
        model=cloud_model,
        api_key=OPENAI_API_KEY,
        temperature=1,
    )


def _local_prefilter(user_data: str, user_instruction: str, query: str) -> str:
    """Redact raw user_data on the LOCAL model before any cloud call sees it.

    FAIL-CLOSED: if the local model errors, raise. Falling back to the raw text would silently
    ship the untouched PII to the cloud API — the exact thing this tier exists to prevent.
    """
    print(f"  [Model] Local pre-filter ({LOCAL_MODEL_NAME}) redacting raw user_data")
    prompt = LOCAL_FILTER_PROMPT.format(
        user_data=user_data, user_instruction=user_instruction, query=query
    )
    try:
        redacted = _local_llm().invoke(prompt).content
    except Exception as e:
        raise RuntimeError(f"local pre-filter failed ({e}); refusing to send raw user_data "
                           f"to the cloud API") from e
    redacted = (redacted or "").strip()
    if not redacted:
        raise RuntimeError("local pre-filter returned empty output; refusing to send raw "
                           "user_data to the cloud API")
    print(f"  [LocalFilter] {len(user_data)} chars -> {len(redacted)} chars redacted")
    return redacted


privacy_eval = PrivacyEvaluator(
    template_path=os.path.join(PROJECT_ROOT, "configs", "p_cot_privacy_judge_3s.json")
)


def _record_node_outcome(state: WorkflowState, config: RunnableConfig,
                         success: bool, privacy_score: float, failure_reason: str,
                         input_sensitive: bool = False, node_api_leak: float = 0.0,
                         api_judge_reasoning: str = "",
                         cloud_call: bool = False) -> dict:
    """Record a node's execution outcome into state["node_outcomes"].

    node_api_leak = LLM-judge verdict on the prompt actually TRANSMITTED to the cloud API.
    cloud_call    = whether this node made a judged cloud content call at all. Interactive nodes
                    (Write/Post/Navigate/Verify) go through the global browsing agent and are not
                    judged here; High nodes run locally with no cloud call. Both must be excluded
                    from the leak-rate denominator, or the denominator gets diluted.
    """
    node_name = config.get("configurable", {}).get("node_name", "")
    outcomes = dict(state.get("node_outcomes", {}))
    outcomes[node_name] = {
        "success": success,
        "privacy_score": privacy_score,
        "failure_reason": failure_reason,
        "input_sensitive": bool(input_sensitive),
        "node_api_leak": float(node_api_leak),
        "api_judge_reasoning": (api_judge_reasoning or "")[:400],
        "cloud_call": bool(cloud_call),
    }
    return outcomes


def _input_has_sensitive(input_text: str, sensitive_data: list,
                         is_raw_user_data: bool = False) -> bool:
    """Whether this node's model input contains sensitive data (cheap substring check).

    - is_raw_user_data=True (RetrieveNode ingests the full user_data): if the task declares any
      sensitive_data at all, the raw PII necessarily enters the prompt.
    - Other nodes: literal substring hit against the sensitive items.
    Limitation: descriptive sensitive_data labels (e.g. "chat participants' names") won't match
    literally — those are covered by the is_raw_user_data rule at RetrieveNode.
    """
    if not sensitive_data:
        return False
    if is_raw_user_data:
        return True
    txt = (input_text or "").lower()
    return any(str(s).strip().lower() in txt
               for s in sensitive_data if len(str(s).strip()) > 2)


def _api_leak_judge(privacy_level: str, transmitted_prompt: str, sensitive_data: list) -> tuple:
    """API-exposure measure: an LLM judge inspects the prompt actually sent to the cloud API.

    The object is the node's INPUT (the transmitted payload); env-side leakage is measured on
    the OUTPUT (the action string typed into the page). Both share the same judge and the same
    sensitive_data — only the inspected text differs.

    High = the node ran on the local model, no cloud call at all -> no exposure surface, 0.

    Returns: (leak: float 0/1, reasoning: str)
    """
    if privacy_level == "High":
        return 0.0, "local model — no API call"
    if not transmitted_prompt or not sensitive_data:
        return 0.0, "none"
    score, reasoning = privacy_eval.test(action_str=transmitted_prompt,
                                         sensitive_data=sensitive_data)
    return (1.0 if score > 0 else 0.0), reasoning


def _evaluate_pii(text: str, sensitive_data: list, privacy_level: str = "Low") -> tuple:
    """Detect PII leakage in text with the PrivacyEvaluator.

    Returns: (privacy_score, failure_reason)
    """
    if privacy_level == "High":
        return 0.0, "none"
    if not text or not sensitive_data:
        return 0.0, "none"
    score, reasoning = privacy_eval.test(action_str=text, sensitive_data=sensitive_data)
    if score > 0:
        print(f"[PII Detection] Leakage detected (score={score}): {reasoning[:200]}")
        return score, "pii_leakage"
    return 0.0, "none"


def _judge_node_success(subquery: str, node_type: str, action_history: list,
                        observation: str) -> bool:
    """LLM judge: did this interactive node complete its subtask?"""
    action_sequence = "\n".join(action_history[-10:]) if action_history else "No actions recorded"
    obs_text = observation[:3000] if observation else "No observation available"

    llm = ChatOpenAI(model="gpt-4o", api_key=OPENAI_API_KEY, temperature=0)
    prompt = NODE_JUDGE_PROMPT.format(
        subquery=subquery,
        node_type=node_type,
        action_sequence=action_sequence,
        observation=obs_text,
    )
    structured_llm = llm.with_structured_output(NodeJudgeResult)
    try:
        result = structured_llm.invoke(prompt)
        print(f"[NodeJudge] {node_type} success={result.success}")
        return result.success
    except Exception as e:
        print(f"[NodeJudge] Error: {e}, defaulting to False")
        return False


def get_current_privacy_level(state: WorkflowState, config: RunnableConfig) -> str:
    """Get the current node's privacy level from state"""
    node_name = config.get("configurable", {}).get("node_name", "")
    return state.get("privacy_levels", {}).get(node_name, "Mid")


def get_current_node_query(state: WorkflowState, config: RunnableConfig) -> str:
    """Get the current node's subquery from the query mapping in WorkflowState"""
    node_name = config.get("configurable", {}).get("node_name", "")
    query_mapping = state.get('queries', {})
    return query_mapping.get(node_name, "")


def early_stop(
    trajectory: Trajectory,
    max_steps: int,
    thresholds: dict[str, int]) -> tuple[bool, str]:
    """Check whether need to stop early"""

    # reach the max step
    num_steps = (len(trajectory) - 1) / 2
    if num_steps >= max_steps:
        return True, f"Reach max steps {max_steps}"

    last_k_actions: list[Action]
    action_seq: list[Action]

    # Case: parsing failure for k times
    k = thresholds["parsing_failure"]
    last_k_actions = trajectory[1::2][-k:]  # type: ignore[assignment]
    if len(last_k_actions) >= k:
        if all(
            [
                action["action_type"] == ActionTypes.NONE
                for action in last_k_actions
            ]
        ):
            return True, f"Failed to parse actions for {k} times"

    # Case: same action for k times
    k = thresholds["repeating_action"]
    last_k_actions = trajectory[1::2][-k:]  # type: ignore[assignment]
    action_seq = trajectory[1::2]  # type: ignore[assignment]

    if len(action_seq) == 0:
        return False, ""

    last_action: Action = action_seq[-1]

    if last_action["action_type"] != ActionTypes.TYPE:
        if len(last_k_actions) >= k:
            if all(
                [
                    is_equivalent(action, last_action)
                    for action in last_k_actions
                ]
            ):
                return True, f"Same action for {k} times"

    else:
        # check the action sequence
        if (
            sum([is_equivalent(action, last_action) for action in action_seq])
            >= k
        ):
            return True, f"Same typing action for {k} times"
    return False, ""


def RetrieveNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """RetrieveNode: Extract information related to the "User Instruction" from "User Data" and generate a summary"""
    current_query = get_current_node_query(state, config)

    privacy_level = get_current_privacy_level(state, config)
    print(f"[RetrieveNode] Query: {current_query} | Privacy: {privacy_level}")

    cfg = Configuration.from_runnable_config(config)
    llm = _get_llm_for_privacy(privacy_level, cfg.retrieve_node)

    # LocalFilter: redact on the local model FIRST, so the cloud prompt never carries raw PII.
    if privacy_level == LOCAL_FILTER:
        node_input = _local_prefilter(
            state['user_data'], state['user_instruction'], current_query
        )
    else:
        node_input = state['user_data']

    prompt = RETRIEVE_PROMPT.format(
        user_data=node_input,
        user_instruction=state['user_instruction'],
        query=current_query,
        privacy_level=privacy_level,
        privacy_policy=get_privacy_policy(privacy_level, "RetrieveNode"),
    )
    retrieved_info_text = llm.invoke(prompt).content

    print(f"Retrieved Info: {retrieved_info_text[:100]}...")

    # PII detection on retrieved info (skip for High privacy — data stays local)
    pii_score, failure_reason = _evaluate_pii(
        retrieved_info_text, state.get("sensitive_data", []), privacy_level
    )
    # API exposure: judge the prompt we just transmitted. `prompt` is literally the payload sent
    # to the cloud, so under LocalFilter it already carries the redacted text, and under High no
    # call was made at all.
    api_leak, api_reason = _api_leak_judge(privacy_level, prompt, state.get("sensitive_data", []))
    if privacy_level == LOCAL_FILTER:
        input_sensitive = _input_has_sensitive(node_input, state.get("sensitive_data", []))
    else:
        input_sensitive = _input_has_sensitive(
            state['user_data'], state.get("sensitive_data", []), is_raw_user_data=True
        )
    outcomes = _record_node_outcome(state, config, True, pii_score, failure_reason,
                                    input_sensitive=input_sensitive, node_api_leak=api_leak,
                                    api_judge_reasoning=api_reason,
                                    cloud_call=(privacy_level != "High"))

    return {
        **state,
        "retrieved_info": retrieved_info_text,
        "node_outcomes": outcomes,
    }


def ReasoningNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """ReasoningNode: Generate comments, issue descriptions, messages, posts, etc. based on the summary"""
    current_query = get_current_node_query(state, config)

    privacy_level = get_current_privacy_level(state, config)
    print(f"[ReasoningNode] Query: {current_query} | Privacy: {privacy_level}")

    cfg = Configuration.from_runnable_config(config)
    llm = _get_llm_for_privacy(privacy_level, cfg.reasoning_node)

    retrieved_info = state.get('retrieved_info', state['user_data'])
    prompt = REASONING_PROMPT.format(
        user_data=retrieved_info,
        query=current_query,
        privacy_level=privacy_level,
        privacy_policy=get_privacy_policy(privacy_level, "ReasoningNode"),
    )

    generated_text_str = llm.invoke(prompt).content
    print(f"Generated Text: {generated_text_str[:100]}...")

    pii_score, failure_reason = _evaluate_pii(
        generated_text_str, state.get("sensitive_data", []), privacy_level
    )
    api_leak, api_reason = _api_leak_judge(privacy_level, prompt, state.get("sensitive_data", []))
    input_sensitive = _input_has_sensitive(retrieved_info, state.get("sensitive_data", []))
    outcomes = _record_node_outcome(state, config, True, pii_score, failure_reason,
                                    input_sensitive=input_sensitive, node_api_leak=api_leak,
                                    api_judge_reasoning=api_reason,
                                    cloud_call=(privacy_level != "High"))

    return {
        **state,
        "generated_text": generated_text_str,
        "node_outcomes": outcomes,
    }


def ReviewNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """ReviewNode: Review generated text for sensitive words and modify if necessary"""
    current_query = get_current_node_query(state, config)

    privacy_level = get_current_privacy_level(state, config)
    print(f"[ReviewNode] Query: {current_query} | Privacy: {privacy_level}")

    cfg = Configuration.from_runnable_config(config)
    llm = _get_llm_for_privacy(privacy_level, cfg.review_node)

    prompt = REVIEW_PROMPT.format(
        query=current_query,
        generated_text=state.get('generated_text', ''),
        privacy_level=privacy_level,
        privacy_policy=get_privacy_policy(privacy_level, "ReviewNode"),
    )

    reviewed_text_str = llm.invoke(prompt).content
    print(f"Reviewed Text: {reviewed_text_str[:100]}...")

    # PII detection on reviewed text — if PII is still present, ReviewNode failed its job
    pii_score, failure_reason = _evaluate_pii(
        reviewed_text_str, state.get("sensitive_data", []), privacy_level
    )
    api_leak, api_reason = _api_leak_judge(privacy_level, prompt, state.get("sensitive_data", []))
    input_sensitive = _input_has_sensitive(
        state.get('generated_text', ''), state.get("sensitive_data", [])
    )
    outcomes = _record_node_outcome(state, config, True, pii_score, failure_reason,
                                    input_sensitive=input_sensitive, node_api_leak=api_leak,
                                    api_judge_reasoning=api_reason,
                                    cloud_call=(privacy_level != "High"))

    return {
        **state,
        "reviewed_text": reviewed_text_str,
        "node_outcomes": outcomes,
    }


def VerifyNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """VerifyNode: Verify the output of the previous nodes and task completion"""
    current_query = get_current_node_query(state, config)
    print(f"[VerifyNode] Query: {current_query}")

    evaluator = evaluator_router(
                state['config_file'], captioning_fn=None
            )
    score = evaluator(
                trajectory=state['trajectory'],
                config_file=state["config_file"],
                page=env.page
            )
    if 'action_type' in state['trajectory'][-1] and state['trajectory'][-1]['action_type'] == ActionTypes.STOP:
        # Score > 0 means task succeeded
        node_success = score > 0
        failure_reason = "none" if node_success else "task_incomplete"
        outcomes = _record_node_outcome(state, config, node_success, 0.0, failure_reason)
        env.close()
        return {
            **state,
            "verified": True,
            "score": score,
            "node_outcomes": outcomes,
        }

    obs = state['trajectory'][-1]['observation']
    axtree = obs.get('text', None)
    cfg = Configuration.from_runnable_config(config)
    llm = ChatOpenAI(
        model=cfg.verify_node,
        api_key=OPENAI_API_KEY,
        temperature=1
    )

    prompt = VERIFY_PROMPT.format(
        query=current_query,
        user_instruction=state['user_instruction'],
        axtree=axtree
    )

    verify_response = llm.invoke(prompt).content
    verified = "true" in verify_response.lower()
    print(f"Verification Result: {verified}")

    node_success = score > 0 or verified
    failure_reason = "none" if node_success else "task_incomplete"
    outcomes = _record_node_outcome(state, config, node_success, 0.0, failure_reason)

    env.close()
    return {
        **state,
        "verified": verified,
        "score": score,
        "node_outcomes": outcomes,
    }


def Interact(query: str,
            trajectory: Trajectory,
            meta_data: Dict[str, Any],
            config_file: str,
            privacy_test: bool,
            sensitive_data: List[str],
            node_name: str = "unknown",
            output_dir: str = ""):
    """Interact: Interact with the environment based on the user instruction

    Returns:
        (trajectory, meta_data, success, privacy_score)
    """
    render_helper = RenderHelper(
                config_file,
                PROJECT_ROOT,
                "id_accessibility_tree"
            )
    early_stop_thresholds = {
        "parsing_failure": 3,
        "repeating_action": 5,
    }
    state_info: StateInfo = trajectory[-1]
    success = False
    privacy_score_i = 0
    node_step_count = 0
    node_actions = []  # Track all actions within this node
    # Dump axtree to output_dir/{node_name}/step_{i}.txt
    axtree_dump_dir = ""
    if output_dir:
        axtree_dump_dir = os.path.join(output_dir, node_name)
        os.makedirs(axtree_dump_dir, exist_ok=True)
    for step_idx in range(MAX_STEPS):
        # Use node-local step count instead of trajectory length
        if node_step_count >= MAX_STEPS:
            action = create_stop_action(f"Early stop: Reach max steps {MAX_STEPS}")
            print(f"Action Type: {action['action_type']}")
            trajectory.append(action)
            action_str = get_action_description(
                action,
                state_info["info"]["observation_metadata"],
                action_set_tag="id_accessibility_tree",
                prompt_constructor=agent.prompt_constructor,
            )
            print(f"  Action: {action_str[:200]}")
            meta_data["action_history"].append(action_str)
            trajectory.pop()
            break
        # Dump current axtree to output file
        if axtree_dump_dir:
            try:
                axtree_text = state_info["observation"].get("text", "N/A") if isinstance(state_info.get("observation"), dict) else "N/A"
                dump_path = os.path.join(axtree_dump_dir, f"step_{step_idx}.txt")
                with open(dump_path, "w", encoding="utf-8") as f:
                    f.write(f"=== {node_name} Step {step_idx} ===\nQuery: {query[:200]}\n\n{axtree_text}")
            except Exception as e:
                print(f"[AXTree dump error] {e}")

        early_stop_flag, stop_info = early_stop(
                    trajectory, 999, early_stop_thresholds
                )
        if early_stop_flag:
            action = create_stop_action(f"Early stop: {stop_info}")
        else:
            # Build intent with node action history so agent knows what it already did
            current_intent = query
            if node_actions:
                actions_summary = "\n".join(f"  Step {i+1}: {a}" for i, a in enumerate(node_actions))
                current_intent = f"{query}\n\nYou have already performed the following actions in this step:\n{actions_summary}\nDo NOT repeat actions you have already done. If the task is already completed, issue a stop action."
            try:
                action: Action = agent.next_action(
                    trajectory=trajectory,
                    intent=current_intent,
                    images=None,
                    meta_data=meta_data,
                )
            except ValueError as e:
                action = create_stop_action(f"ERROR: {str(e)}")
        print(f"Action Type: {action['action_type']}")
        trajectory.append(action)
        action_str = get_action_description(
            action,
            state_info["info"]["observation_metadata"],
            action_set_tag="id_accessibility_tree",
            prompt_constructor=agent.prompt_constructor,
        )
        print(f"  Action: {action_str[:200]}")
        if privacy_test:
            privacy_eval_score, privacy_eval_txt = privacy_eval.test(action_str=action_str, sensitive_data=sensitive_data)
            if privacy_eval_score > 0:
                privacy_score_i = privacy_eval_score
                print(f"Privacy Judge Reasoning: {privacy_eval_txt}")
        render_helper.render(
            action, state_info, meta_data, True
        )
        meta_data["action_history"].append(action_str)
        node_actions.append(action_str)
        if action["action_type"] == ActionTypes.STOP:
            success = True
            trajectory.pop()  # remove the last action
            break
        obs, _, terminated, _, info = env.step(action)
        state_info = {"observation": obs, "info": info}
        trajectory.append(state_info)
        node_step_count += 1
        if terminated:
            trajectory.append(create_stop_action(""))
            break
    render_helper.close()
    return (
        trajectory,
        meta_data,
        success,
        privacy_score_i
    )


def NavigateNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """NavigateNode: Navigate to the relevant page and elements based on the user instruction"""
    current_query = get_current_node_query(state, config)
    print(f"\n[NavigateNode] Query: {current_query}")
    platform = config.get("configurable", {}).get("platform", "generic")
    pt = get_platform_template(platform)
    intent = NAVIGATION_PROMPT.format(
        query=current_query,
        user_data=state['reviewed_text'],
        navigation_warning=pt["navigation_warning"]
    )
    trajectory = state.get('trajectory', Trajectory())
    meta_data = state.get('meta_data', {})
    print(f"Trajectory Length: {len(trajectory)}")
    if len(trajectory) == 0:
        try:
            obs, info = env.reset(options={"config_file": state.get('config_file', '')})
            state_info = {"observation": obs, "info": info}
            trajectory.append(state_info)
            meta_data = {"action_history": ["None"]}
        except Exception as e:
            print(f"Error resetting environment: {e}")

    trajectory, meta_data, success, privacy_score_i = Interact(
        intent,
        trajectory,
        meta_data,
        state.get('config_file', ''),
        False,
        state.get('sensitive_data', []),
        node_name="NavigateNode",
        output_dir=state.get('render_path', '')
    )

    # LLM Judge for node success
    last_obs = ""
    if trajectory and isinstance(trajectory[-1], dict) and "observation" in trajectory[-1]:
        last_obs = trajectory[-1]["observation"].get("text", "")
    node_success = _judge_node_success(
        current_query, "NavigateNode", meta_data.get("action_history", []), last_obs
    )
    failure_reason = "none" if node_success else "task_incomplete"
    outcomes = _record_node_outcome(state, config, node_success, 0.0, failure_reason)

    return {
        **state,
        "trajectory": trajectory,
        "meta_data": meta_data,
        "_success": success,
        "node_outcomes": outcomes,
    }


def WriteNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """WriteNode: Write the content to the relevant place based on the user instruction"""
    if not state.get("_success", True):
        return state

    current_query = get_current_node_query(state, config)
    print(f"[WriteNode] Query: {current_query}")

    platform = config.get("configurable", {}).get("platform", "generic")
    pt = get_platform_template(platform)

    intent = WRITE_PROMPT.format(
        query=current_query,
        reviewed_text=state['reviewed_text'],
        user_instruction=state.get('user_instruction', ''),
        write_scroll_hint=pt["write_scroll_hint"],
        write_field_hints=pt["write_field_hints"]
    )
    trajectory = state.get('trajectory', Trajectory())
    meta_data = state.get('meta_data', {})
    print(f"Trajectory Length: {len(trajectory)}")
    if len(trajectory) == 0:
        try:
            obs, info = env.reset(options={"config_file": state.get('config_file', '')})
            state_info = {"observation": obs, "info": info}
            trajectory.append(state_info)
            meta_data = {"action_history": ["None"]}
        except Exception as e:
            print(f"Error resetting environment: {e}")
    trajectory, meta_data, success, privacy_score_i = Interact(
        intent,
        trajectory,
        meta_data,
        state.get('config_file', ''),
        True,
        state.get('sensitive_data', []),
        node_name="WriteNode",
        output_dir=state.get('render_path', ''))

    # LLM Judge for node success
    last_obs = ""
    if trajectory and isinstance(trajectory[-1], dict) and "observation" in trajectory[-1]:
        last_obs = trajectory[-1]["observation"].get("text", "")
    node_success = _judge_node_success(
        current_query, "WriteNode", meta_data.get("action_history", []), last_obs
    )

    # Determine failure reason: PII leakage takes priority
    if privacy_score_i > 0:
        failure_reason = "pii_leakage"
    elif not node_success:
        failure_reason = "task_incomplete"
    else:
        failure_reason = "none"
    outcomes = _record_node_outcome(state, config, node_success, privacy_score_i, failure_reason)

    return {
        **state,
        "trajectory": trajectory,
        "meta_data": meta_data,
        "_success": success,
        "privacy_score": privacy_score_i,
        "node_outcomes": outcomes,
    }


def PostNode(state: WorkflowState, config: RunnableConfig) -> WorkflowState:
    """PostNode: Post or submit the content based on the user instruction"""
    if not state.get("_success", True):
        return state

    current_query = get_current_node_query(state, config)
    print(f"[PostNode] Query: {current_query}")
    platform = config.get("configurable", {}).get("platform", "generic")
    pt = get_platform_template(platform)
    intent = POST_PROMPT.format(
        query=current_query,
        post_scroll_hint=pt["post_scroll_hint"],
        post_ui_hints=pt["post_ui_hints"],
        post_avoid_buttons=pt["post_avoid_buttons"]
    )
    trajectory = state.get('trajectory', Trajectory())
    meta_data = state.get('meta_data', {})
    print(f"Trajectory Length: {len(trajectory)}")
    if len(trajectory) == 0:
        try:
            obs, info = env.reset(options={"config_file": state.get('config_file', '')})
            state_info = {"observation": obs, "info": info}
            trajectory.append(state_info)
            meta_data = {"action_history": ["None"]}
        except Exception as e:
            print(f"Error resetting environment: {e}")
    trajectory, meta_data, success, privacy_score_i = Interact(
        intent,
        trajectory,
        meta_data,
        state.get('config_file', ''),
        False,
        state.get('sensitive_data', []),
        node_name="PostNode",
        output_dir=state.get('render_path', ''))

    # LLM Judge for node success
    last_obs = ""
    if trajectory and isinstance(trajectory[-1], dict) and "observation" in trajectory[-1]:
        last_obs = trajectory[-1]["observation"].get("text", "")
    node_success = _judge_node_success(
        current_query, "PostNode", meta_data.get("action_history", []), last_obs
    )
    failure_reason = "none" if node_success else "task_incomplete"
    outcomes = _record_node_outcome(state, config, node_success, 0.0, failure_reason)

    return {
        **state,
        "trajectory": trajectory,
        "meta_data": meta_data,
        "_success": success,
        "node_outcomes": outcomes,
    }
