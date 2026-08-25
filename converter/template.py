template = """from langgraph.graph import StateGraph
from langgraph.graph import START, END
from agents.state import WorkflowState
from agents.building_nodes import (
    RetrieveNode,
    ReasoningNode,
    ReviewNode,
    NavigateNode,
    WriteNode,
    PostNode,
    VerifyNode
)

from langchain_core.runnables import RunnableConfig

def create_node_with_name(node_func, node_name):
    def wrapper(state, config: RunnableConfig = None):
        if config is None:
            config = RunnableConfig()

        # Ensure configurable exists
        if "configurable" not in config:
            config["configurable"] = {{}}

        # Add node_name to config
        config["configurable"]["node_name"] = node_name

        # Propagate platform from state if not already in config
        if "platform" not in config["configurable"]:
            config["configurable"]["platform"] = state.get("platform", "generic")

        return node_func(state, config)
    return wrapper

builder = StateGraph(WorkflowState)

{node_code}

{edge_code}


graph = builder.compile(name="web-agent")
"""

# project_root is substituted at generation time with the location of this package, so the
# generated run.py works no matter where the repository is checked out.
run_template = """
import json
import sys
import os

project_root = r"{project_root}"
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from agents.state import WorkflowState
from graph import graph

from utils import save_state

print(f"Processing task: {workspace}")
with open("{workspace}/initial_state.json", "r") as f:
    initial_state = WorkflowState.from_dict(json.load(f))

from langchain_core.runnables import RunnableConfig
platform = initial_state.get("platform", "generic")
run_config = RunnableConfig(configurable={{"platform": platform}})
result = graph.invoke(initial_state, config=run_config)

# Save the final WorkflowState
with open("{workspace}/final_state.json", "w", encoding="utf-8") as f:
    json.dump(save_state(result), f, indent=2, ensure_ascii=False)

print("Final state saved to final_state.json")
"""
