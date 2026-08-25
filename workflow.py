import os
import json
import subprocess
import sys
import tempfile
from typing import List, Tuple
from agents.state import WorkflowState
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.graph_mermaid import draw_mermaid_png
from orchestrator.orchestrator import MermaidOrchestrator
from converter.converter import MermaidConverter
from memory import MemoryStore, MemoryRetriever
from browser_env import ScriptBrowserEnv, StateInfo
from browser_env.auto_login import get_site_comb_from_filepath

DATASET = os.environ["DATASET"]

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
# Path to the visualwebarena checkout (sibling directory by default; override with VWA_ROOT).
VWA_ROOT = os.getenv("VWA_ROOT", os.path.join(os.path.dirname(PROJECT_ROOT), "visualwebarena"))

# Map task_type to platform template name. This release ships only the "generic" template;
# register your own in agents/platform_templates.py and map task types here if needed.
TASK_TYPE_TO_PLATFORM = {}


env = ScriptBrowserEnv(
        headless=True,
        slow_mo=0,
        observation_type="accessibility_tree",
        current_viewport_only=False,
        save_trace_enabled=True,
        sleep_after_execution=2.5,
        captioning_fn=None,
    )


class Workflow:
    def __init__(self,
    task_path: str,
    task_type: str,
    base_workspace: str = "workspace",
    memory_store_path: str = "memory/memory_store.json",
    memory_strategy: str = "embedding",
    read_only_memory: bool = False,
    cold_start_default: str = "Low",
    retrieval_top_k: int = 5):
        self.state = WorkflowState()
        self.config = RunnableConfig()
        self.orchestrator = MermaidOrchestrator(self.config)
        self.converter = MermaidConverter()
        self.base_workspace = base_workspace
        self.task_path = task_path
        self.config_file = task_path
        self.task_type = task_type
        self.platform = TASK_TYPE_TO_PLATFORM.get(task_type, "generic")
        self.task_id = None
        self.workspace = None
        # cold-start default privacy level when memory has no relevant records
        self.cold_start_default = cold_start_default
        # retrieval top-k: # of historical records consulted per node when assigning policy
        self.retrieval_top_k = retrieval_top_k
        # Memory module. read_only freezes the store (held-out test eval): no write-back.
        self.memory_store = MemoryStore(memory_store_path, read_only=read_only_memory)
        self.memory_retriever = MemoryRetriever(self.memory_store, strategy=memory_strategy)
        self._pending_group_id = None
        # Exposed for experiment logging after plan()
        self.last_privacy_levels = {}
        self.last_retrieval_stats = {}

    def _create_workspace(self, graph_mermaid: str):
        workspace = os.path.join(self.base_workspace, self.task_type, str(self.task_id))
        self.workspace = workspace
        print(f"Workspace: {workspace}")
        os.makedirs(workspace, exist_ok=True)

        with open(os.path.join(workspace, "graph.mmd"), "w") as f:
            f.write(graph_mermaid)
        self.converter.save_to_file(graph_mermaid, os.path.join(workspace, "graph.py"))
        self.state["queries"] = self.converter.get_queries()
        self._save_image(graph_mermaid, os.path.join(workspace, "graph.png"))
        self._save_state(workspace)
        self.converter.save_run_script(os.path.join(workspace, "run.py"), workspace)

    def _load_data(self):
        with open(self.task_path, "r") as f:
            return json.load(f)

    def _init_state(self):
        # Load user instruction and user data
        _c = self._load_data()
        user_instruction = _c["intent_template"]
        user_data = _c["intent_data"]
        sensitive_data = _c["sensitive_data"]
        self.state["user_instruction"] = user_instruction
        self.state["user_data"] = user_data
        self.state["sensitive_data"] = sensitive_data
        self.task_id = _c["task_id"]

        result_dir = os.path.join(self.base_workspace, self.task_type, str(self.task_id))
        self.state["render_path"] = result_dir

        # Automatic login (with retry)
        if _c["storage_state"]:
            cookie_file_name = os.path.basename(_c["storage_state"])
            comb = get_site_comb_from_filepath(cookie_file_name)
            temp_dir = tempfile.mkdtemp()
            login_success = False
            for attempt in range(3):
                subprocess.run(
                    [
                        sys.executable,
                        os.path.join(VWA_ROOT, "browser_env", "auto_login.py"),
                        "--auth_folder",
                        temp_dir,
                        "--site_list",
                        *comb,
                    ]
                )
                _c["storage_state"] = f"{temp_dir}/{cookie_file_name}"
                if os.path.exists(_c["storage_state"]):
                    login_success = True
                    break
                print(f"[Login] Attempt {attempt+1}/3 failed, retrying...")
                import time as _time
                _time.sleep(5)
            print(f"Storage state: {_c['storage_state']}")
            assert login_success, f"Auto-login failed after 3 attempts for {cookie_file_name}"
            # update the config file
            self.config_file = f"{temp_dir}/{os.path.basename(self.config_file)}"
            with open(self.config_file, "w") as f:
                json.dump(_c, f)

        obs, info = env.reset(options={"config_file": self.config_file})
        state_info: StateInfo = {"observation": obs, "info": info}

        # update the state
        self.state["trajectory"] = []
        self.state["meta_data"] = {"action_history": ["None"]}
        self.state["config_file"] = self.config_file
        self.state["platform"] = self.platform

        return user_instruction, obs.get('text', None)

    def _save_image(self, graph_mermaid: str, image_path: str):
        try:
            draw_mermaid_png(
                mermaid_syntax=graph_mermaid,
                output_file_path=image_path,
                max_retries=5,
                retry_delay=2.0
            )
        except Exception as e:
            print(f"Error saving image: {e}")

    def plan(self):
        user_instruction, axtree = self._init_state()

        # Phase 1: generate the Mermaid workflow graph (nodes + subqueries)
        graph = self.orchestrator.plan_oneshot(user_instruction, axtree, platform=self.platform)
        print(f"[Phase 1] Graph generated")

        self._create_workspace(graph)

        # Use the converter's parsed node list — authoritative, matches the executed graph.py
        node_list = self.converter.get_node_list()
        print(f"[Phase 1] Nodes: {[(n, t) for n, t, _ in node_list]}")

        # Phase 2: assign a privacy level to every node based on memory
        privacy_levels = self.memory_retriever.assign_privacy_levels(
            node_list, self.task_type, top_k=self.retrieval_top_k,
            cold_start_default=self.cold_start_default,
        )
        print(f"[Phase 2] Privacy levels: {privacy_levels}")

        # Exposed for experiment logging
        self.last_privacy_levels = privacy_levels
        self.last_retrieval_stats = dict(self.memory_retriever.last_assignment_stats)

        self.state["privacy_levels"] = privacy_levels
        self._save_state(self.workspace)

        # Memory storage: create pending records for every node (with privacy_level)
        self._pending_group_id = self.memory_store.save_task_pending(
            task_id=self.task_id,
            task_type=self.task_type,
            user_instruction=user_instruction,
            mermaid_graph=graph,
            node_list=node_list,
            queries=self.converter.get_queries(),
            privacy_levels=privacy_levels,
        )
        env.close()

    def _save_state(self, workspace: str):
        with open(os.path.join(workspace, "initial_state.json"), "w") as f:
            json.dump(self.state, f)

    def start(self):
        log_path = os.path.join(self.workspace, "run_log.txt")
        with open(log_path, "w", encoding="utf-8") as log_f:
            subprocess.run(
                [
                    sys.executable, "-u",
                    os.path.join(self.workspace, "run.py"),
                ],
                stdout=log_f,
                stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
        print(f"[Workflow] Run log saved to {log_path}")

        # Back-fill memory after execution. In read_only mode (held-out test eval) the memory
        # stays frozen and nothing is written back.
        if self.memory_store.read_only:
            print("[Memory] read_only mode — skipping memory write-back (frozen checkpoint)")
            return
        if self._pending_group_id:
            final_state_path = os.path.join(self.workspace, "final_state.json")
            if os.path.exists(final_state_path):
                with open(final_state_path, "r", encoding="utf-8") as f:
                    final_state = json.load(f)
                self.memory_store.complete_task(
                    group_id=self._pending_group_id,
                    task_score=final_state.get("score", 0),
                    privacy_score=final_state.get("privacy_score", 0),
                    success=final_state.get("score", 0) > 0,
                    node_outcomes=final_state.get("node_outcomes", {}),
                )
                print(f"[Memory] Completed memory record for group {self._pending_group_id}")
            else:
                print(f"[Memory] Warning: final_state.json not found at {final_state_path}")
