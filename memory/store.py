import os
import json
from typing import List, Optional
from memory.models import NodeMemoryRecord, TaskMemoryGroup, MemoryStoreData


class MemoryStore:
    """JSON-file-backed memory store, keyed at node granularity."""

    def __init__(self, store_path: str = "memory/memory_store.json", read_only: bool = False):
        self.store_path = store_path
        # read_only: freeze the store — used during held-out test evaluation so that
        # test tasks read a fixed memory checkpoint but never write back to it.
        self.read_only = read_only
        self._data = self._load()

    def _load(self) -> MemoryStoreData:
        if os.path.exists(self.store_path):
            with open(self.store_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return MemoryStoreData(**raw)
        return MemoryStoreData()

    def _save(self):
        if self.read_only:
            return
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        with open(self.store_path, "w", encoding="utf-8") as f:
            json.dump(self._data.model_dump(), f, indent=2, ensure_ascii=False)

    def save_task_pending(
        self,
        task_id: int,
        task_type: str,
        user_instruction: str,
        mermaid_graph: str,
        node_list: list,
        queries: dict,
        privacy_levels: dict = None,
    ) -> str:
        """After planning, create a pending record for every node.

        Args:
            node_list: [(node_name, node_type, subquery), ...]
            queries: {node_name: subquery} mapping extracted by the converter
            privacy_levels: {node_name: "High"/"Mid"/"Low"}

        Returns:
            group_id of the TaskMemoryGroup, used for back-filling results later.
        """
        node_sequence = [n[1] for n in node_list]
        privacy_levels = privacy_levels or {}

        group = TaskMemoryGroup(
            task_id=task_id,
            task_type=task_type,
            user_instruction=user_instruction,
            mermaid_graph=mermaid_graph,
        )

        for i, (node_name, node_type, subquery) in enumerate(node_list):
            record = NodeMemoryRecord(
                node_type=node_type,
                subquery=subquery,
                node_name=node_name,
                task_id=task_id,
                task_type=task_type,
                user_instruction=user_instruction,
                node_sequence=node_sequence,
                position_in_sequence=i,
                privacy_level=privacy_levels.get(node_name, "Mid"),
            )
            self._data.node_records.append(record)
            group.node_records.append(record.record_id)

        self._data.task_groups.append(group)
        self._save()
        print(f"[MemoryStore] Saved {len(node_list)} node records for task {task_id} (group: {group.group_id})")
        return group.group_id

    def complete_task(
        self,
        group_id: str,
        task_score: float,
        privacy_score: float,
        success: bool,
        node_outcomes: dict = None,
    ):
        """After execution, back-fill outcomes into every node record of the task.

        Args:
            node_outcomes: per-node results {node_name: {success, privacy_score, failure_reason, ...}}
        """
        group = None
        for g in self._data.task_groups:
            if g.group_id == group_id:
                group = g
                break

        if group is None:
            print(f"[MemoryStore] Warning: group_id {group_id} not found")
            return

        record_ids = set(group.node_records)
        for record in self._data.node_records:
            if record.record_id in record_ids:
                record.task_score = task_score
                record.privacy_score = privacy_score
                record.task_success = success
                record.completed = True

                if node_outcomes and record.node_name in node_outcomes:
                    outcome = node_outcomes[record.node_name]
                    record.node_success = outcome.get("success", True)
                    record.node_privacy_score = outcome.get("privacy_score", 0.0)
                    record.failure_reason = outcome.get("failure_reason", "none")
                    record.input_sensitive = bool(outcome.get("input_sensitive", False))
                    record.node_api_leak = float(outcome.get("node_api_leak", 0.0))

        group.completed = True
        self._save()
        print(f"[MemoryStore] Completed group {group_id}: score={task_score}, privacy={privacy_score}, success={success}, node_outcomes={len(node_outcomes) if node_outcomes else 0} nodes")

    def get_node_records(
        self,
        node_type: Optional[str] = None,
        task_type: Optional[str] = None,
        completed_only: bool = True,
    ) -> List[NodeMemoryRecord]:
        """Filter records by node_type and/or task_type."""
        results = []
        for record in self._data.node_records:
            if completed_only and not record.completed:
                continue
            if node_type and record.node_type != node_type:
                continue
            if task_type and record.task_type != task_type:
                continue
            results.append(record)
        return results

    def get_all_records(self) -> List[NodeMemoryRecord]:
        return list(self._data.node_records)

    def update_embedding(self, record_id: str, embedding: List[float]):
        """Update one record's subquery embedding."""
        for record in self._data.node_records:
            if record.record_id == record_id:
                record.subquery_embedding = embedding
                self._save()
                return
