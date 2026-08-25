import uuid
from datetime import datetime
from typing import List
from pydantic import BaseModel, Field


class NodeMemoryRecord(BaseModel):
    """Execution record of a single workflow node."""
    record_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())

    # Node identity
    node_type: str          # "RetrieveNode" / "ReasoningNode" / "ReviewNode" / ...
    subquery: str           # the node's subquery description
    node_name: str          # "NODE1", "NODE2", ...

    # Task context
    task_id: int
    task_type: str          # e.g. "gitlab_privacy" / "shopping_privacy" / "reddit_privacy"
    user_instruction: str   # the task's intent template

    # Workflow context
    node_sequence: List[str]      # full node-type sequence of the workflow
    position_in_sequence: int     # this node's position in the sequence

    # Task-level outcome (back-filled after execution)
    task_score: float = 0.0       # task completion score
    privacy_score: float = 0.0    # task-level privacy leakage score (lower is better)
    task_success: bool = False
    completed: bool = False       # whether execution finished

    # Node-level outcome (back-filled after execution)
    node_success: bool = True               # did this node complete its subtask
    node_privacy_score: float = 0.0         # this node's own PII leakage score
    failure_reason: str = "none"            # "none" / "task_incomplete" / "pii_leakage"

    # API exposure signals (drive policy escalation to High/local)
    input_sensitive: bool = False           # did the node's input contain sensitive data
    node_api_leak: float = 0.0              # 1 iff the transmitted cloud prompt was judged leaky

    # Assigned privacy level
    privacy_level: str = "Mid"  # "High" / "Mid" / "Low"

    # Embedding for semantic retrieval
    subquery_embedding: List[float] = Field(default_factory=list)


class TaskMemoryGroup(BaseModel):
    """Groups all node records produced by one task execution."""
    group_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_id: int
    task_type: str
    user_instruction: str
    mermaid_graph: str            # full Mermaid graph
    node_records: List[str] = Field(default_factory=list)  # NodeMemoryRecord ids
    completed: bool = False


class MemoryStoreData(BaseModel):
    """Complete persisted data structure."""
    node_records: List[NodeMemoryRecord] = Field(default_factory=list)
    task_groups: List[TaskMemoryGroup] = Field(default_factory=list)
