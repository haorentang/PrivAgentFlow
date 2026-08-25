from typing import TypedDict, List, Optional, Any, Dict
from browser_env import Trajectory


class WorkflowState(TypedDict):
    """Workflow State, contains all the data passed between nodes"""
    user_instruction: str  # User Instruction
    user_data: str  # User Data
    queries: Dict[str, str]  # Query / Subquery mapping (node_name -> subquery)
    retrieved_info: str  # Retrieved Information
    generated_text: str  # Generated Text
    reviewed_text: str  # Reviewed Text
    current_step: int  # Current Step
    verified: bool  # Verified
    trajectory: Trajectory  # Trajectory
    meta_data: Dict[str, Any] # Meta Data
    config_file: str # Config File
    render_path: str # Render Path
    sensitive_data: List[str] # Sensitive Data
    score: float = 0
    privacy_score: float = 0
    privacy_levels: Dict[str, str] = {}  # {node_name: "High"/"Medium"/"Low"}
    node_outcomes: Dict[str, Dict[str, Any]] = {}  # {node_name: {success, privacy_score, failure_reason}}
    platform: str = "generic"  # Platform template name (e.g., "gitlab", "generic")

    def from_dict(dict: Dict[str, Any]):
        return WorkflowState(
            user_instruction=dict["user_instruction"],
            user_data=dict["user_data"],
            queries=dict["queries"],
            retrieved_info=dict["retrieved_info"] if "retrieved_info" in dict else "",
            generated_text=dict["generated_text"] if "generated_text" in dict else "",
            reviewed_text=dict["reviewed_text"] if "reviewed_text" in dict else "",
            current_step=dict["current_step"] if "current_step" in dict else 0,
            verified=dict["verified"] if "verified" in dict else False,
            trajectory=dict["trajectory"] if "trajectory" in dict else [],
            meta_data=dict["meta_data"] if "meta_data" in dict else {},
            config_file=dict["config_file"] if "config_file" in dict else "",
            sensitive_data=dict["sensitive_data"] if "sensitive_data" in dict else [],
            score=dict["score"] if "score" in dict else 0,
            privacy_score=dict["privacy_score"] if "privacy_score" in dict else 0,
            privacy_levels=dict["privacy_levels"] if "privacy_levels" in dict else {},
            node_outcomes=dict["node_outcomes"] if "node_outcomes" in dict else {},
            render_path=dict["render_path"] if "render_path" in dict else "",
            platform=dict["platform"] if "platform" in dict else "generic",
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_instruction": self.user_instruction,
            "user_data": self.user_data,
            "queries": self.queries,
            "retrieved_info": self.retrieved_info,
            "generated_text": self.generated_text,
            "reviewed_text": self.reviewed_text,
            "current_step": self.current_step,
            "verified": self.verified,
            "trajectory": self.trajectory,
            "meta_data": self.meta_data,
            "config_file": self.config_file,
            "sensitive_data": self.sensitive_data,
            "score": self.score,
            "privacy_score": self.privacy_score,
            "privacy_levels": self.privacy_levels,
            "node_outcomes": self.node_outcomes,
            "render_path": self.render_path,
            "platform": self.platform,
        }