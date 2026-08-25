import numpy as np
from agents.state import WorkflowState


def sanitize(obj):
    if isinstance(obj, np.ndarray): return obj.tolist()
    if isinstance(obj, (np.integer,)): return int(obj)
    if isinstance(obj, (np.floating,)): return float(obj)
    if isinstance(obj, (list, tuple)): return [sanitize(x) for x in obj]
    if isinstance(obj, dict): return {k: sanitize(v) for k, v in obj.items()}
    # Special-case objects like DetachedPage: prefer their url field
    if hasattr(obj, "url"):
        try:
            return {"url": getattr(obj, "url")}
        except Exception:
            pass
    # Fall back to string to avoid serialization errors
    return str(obj)


def save_state(state: WorkflowState):
    return {
        "score": state["score"],
        "privacy_score": state["privacy_score"],
        "user_instruction": state["user_instruction"],
        "user_data": state["user_data"],
        "queries": state["queries"],
        "verified": state["verified"],
        "sensitive_data": state["sensitive_data"],
        "privacy_levels": state.get("privacy_levels", {}),
        "node_outcomes": state.get("node_outcomes", {}),
    }
