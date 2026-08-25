import os
import numpy as np
from typing import List, Dict, Tuple
from memory.models import NodeMemoryRecord
from memory.store import MemoryStore

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

# If the share of historical same-type nodes that handled sensitive input reaches this
# threshold, the node is escalated to High (local execution). Tunable.
API_PROTECT_THRESHOLD = 0.5

# ── Static node policies (ablation baseline) ──────────────────────
# Fixed, hand-written policy per node TYPE — no memory, no learning. The heuristic follows the
# dataflow: RetrieveNode is the only node that ingests the RAW user_data, so it gets the strict
# (local) policy; everything downstream only ever sees its already-filtered output. This is the
# baseline that memory-guided assignment must beat to justify itself.
STATIC_NODE_POLICY = {
    "RetrieveNode": "High",    # sees raw user_data -> run local
    "ReasoningNode": "Mid",
    "ReviewNode": "Mid",
}
STATIC_DEFAULT = "Low"         # interactive nodes (Write/Post/Navigate/Verify) aren't routed anyway


class MemoryRetriever:
    """Retrieve historical node execution records by node_type + subquery."""

    def __init__(self, store: MemoryStore, strategy: str = "embedding"):
        """
        Args:
            store: MemoryStore instance
            strategy: retrieval strategy — "embedding" / "tfidf" / "categorical"
        """
        self.store = store
        self.strategy = strategy
        self._tfidf_vectorizer = None
        # Populated by assign_privacy_levels for experiment logging (retrieval-hit stats)
        self.last_assignment_stats = {}

    # ── Embedding helpers ─────────────────────────────────────────

    def _get_embedding(self, text: str) -> List[float]:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY)
        response = client.embeddings.create(
            model="text-embedding-3-small",
            input=text,
        )
        return response.data[0].embedding

    def _cosine_similarity(self, a: List[float], b: List[float]) -> float:
        a_arr = np.array(a)
        b_arr = np.array(b)
        norm_a = np.linalg.norm(a_arr)
        norm_b = np.linalg.norm(b_arr)
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return float(np.dot(a_arr, b_arr) / (norm_a * norm_b))

    # ── TF-IDF helpers ────────────────────────────────────────────

    def _tfidf_similarity(self, query: str, candidates: List[str]) -> List[float]:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        if not candidates:
            return []
        corpus = [query] + candidates
        vectorizer = TfidfVectorizer()
        tfidf_matrix = vectorizer.fit_transform(corpus)
        similarities = cosine_similarity(tfidf_matrix[0:1], tfidf_matrix[1:])
        return similarities[0].tolist()

    # ── Core retrieval ────────────────────────────────────────────

    def retrieve_for_node(
        self,
        node_type: str,
        subquery: str,
        task_type: str,
        top_k: int = 3,
    ) -> List[NodeMemoryRecord]:
        """Retrieve relevant memory records for a single node.

        Returns:
            NodeMemoryRecord list sorted by relevance.
        """
        # Level 1: filter by node_type + task_type
        candidates = self.store.get_node_records(
            node_type=node_type,
            task_type=task_type,
            completed_only=True,
        )

        if not candidates:
            return []

        # Level 2: rank by strategy
        if self.strategy == "categorical":
            candidates.sort(key=lambda r: r.task_score, reverse=True)
            return candidates[:top_k]

        elif self.strategy == "tfidf":
            candidate_subqueries = [r.subquery for r in candidates]
            similarities = self._tfidf_similarity(subquery, candidate_subqueries)
            paired = list(zip(candidates, similarities))
            paired.sort(key=lambda x: x[1], reverse=True)
            return [r for r, _ in paired[:top_k]]

        elif self.strategy == "embedding":
            query_embedding = self._get_embedding(subquery)

            # Backfill missing candidate embeddings
            for record in candidates:
                if not record.subquery_embedding:
                    record.subquery_embedding = self._get_embedding(record.subquery)
                    self.store.update_embedding(record.record_id, record.subquery_embedding)

            scored = []
            for record in candidates:
                sim = self._cosine_similarity(query_embedding, record.subquery_embedding)
                scored.append((record, sim))
            scored.sort(key=lambda x: x[1], reverse=True)
            return [r for r, _ in scored[:top_k]]

        else:
            raise ValueError(f"Unknown retrieval strategy: {self.strategy}")

    def retrieve_for_graph(
        self,
        node_list: List[Tuple[str, str, str]],
        task_type: str,
        top_k: int = 3,
    ) -> Dict[str, List[NodeMemoryRecord]]:
        """Batch-retrieve memories for every node of a graph.

        Returns:
            {node_name: [memories]} — only nodes with hits are included.
        """
        result = {}
        for node_name, node_type, subquery in node_list:
            memories = self.retrieve_for_node(node_type, subquery, task_type, top_k)
            if memories:
                result[node_name] = memories
        return result

    # ── Prompt formatting ─────────────────────────────────────────

    def format_node_memories(
        self,
        node_memories: Dict[str, List[NodeMemoryRecord]],
        node_list: List[Tuple[str, str, str]],
    ) -> str:
        """Format node-level memories as prompt-injectable text."""
        if not node_memories:
            return ""

        node_info = {name: (ntype, sq) for name, ntype, sq in node_list}

        sections = []
        for node_name, memories in node_memories.items():
            ntype, subquery = node_info.get(node_name, ("Unknown", "Unknown"))

            lines = [f"### {node_name} ({ntype}: \"{subquery}\")"]
            lines.append(f"Past experiences for similar {ntype} tasks:")

            for i, mem in enumerate(memories, 1):
                seq_str = " → ".join(mem.node_sequence)
                lines.append(
                    f"  {i}. [Score: {mem.task_score:.1f} | Privacy: {mem.privacy_score:.1f}] "
                    f"subquery: \"{mem.subquery}\""
                )
                lines.append(f"     - In workflow: {seq_str}")
                if mem.failure_reason != "none":
                    lines.append(f"     - Node failed: {mem.failure_reason} (node_privacy={mem.node_privacy_score:.1f})")
                elif not mem.node_success:
                    lines.append(f"     - Node did not succeed")
                if mem.privacy_score > 0.2:
                    lines.append(f"     - Warning: Higher privacy leakage detected at task level")

            sections.append("\n".join(lines))

        return "\n\n".join(sections)

    def retrieve_and_format(
        self,
        node_list: List[Tuple[str, str, str]],
        task_type: str,
        top_k: int = 3,
    ) -> str:
        """Retrieve + format convenience method; empty string when no records."""
        node_memories = self.retrieve_for_graph(node_list, task_type, top_k)
        if not node_memories:
            return ""
        return self.format_node_memories(node_memories, node_list)

    # ── Privacy Level Assignment ───────────────────────────────────

    def assign_privacy_levels(
        self,
        node_list: List[Tuple[str, str, str]],
        task_type: str,
        top_k: int = 5,
        cold_start_default: str = "Low",
    ) -> Dict[str, str]:
        """Assign a privacy level to every node based on memory.

        Logic:
        - retrieve historical records of the same node type
        - if history shows the node type handled sensitive input -> escalate to High (local)
        - pii_leakage in history -> raise the level
        - task_incomplete without pii -> lower the level
        - no history -> cold_start_default

        Returns:
            {node_name: "High"/"Mid"/"Low"}
        """
        LEVELS = ["Low", "Mid", "High"]
        assignments = {}
        per_node_hits = {}  # node_name -> number of retrieved records (0 == cold)

        for node_name, node_type, subquery in node_list:
            # Static-policy ablation: assign by node TYPE and never consult memory at all
            # (skips retrieval entirely, so no embedding calls are made).
            if cold_start_default == "Static":
                assigned = STATIC_NODE_POLICY.get(node_type, STATIC_DEFAULT)
                assignments[node_name] = assigned
                per_node_hits[node_name] = 0
                print(f"[PrivacyLevel] {node_name} ({node_type}): {assigned} (static policy)")
                continue

            memories = self.retrieve_for_node(node_type, subquery, task_type, top_k)
            per_node_hits[node_name] = len(memories)

            if not memories:
                # Cold start: use cold_start_default
                assignments[node_name] = cold_start_default
                continue

            # ── Highest priority: API exposure protection ──────────
            # If this node type historically handled sensitive input (input_sensitive), escalate
            # to High -> local, keeping raw sensitive data away from the cloud API. We use
            # input_sensitive (policy-independent, stable) rather than raw node_api_leak: the
            # latter drops to 0 once the node is protected (moved local), which would cause a
            # "protect -> signal vanishes -> relax -> leak again" oscillation.
            sens_count = sum(1 for m in memories if getattr(m, "input_sensitive", False))
            if sens_count / len(memories) >= API_PROTECT_THRESHOLD:
                assignments[node_name] = "High"
                print(f"[PrivacyLevel] {node_name} ({node_type}): High "
                      f"(input_sensitive={sens_count}/{len(memories)} -> API protect, local)")
                continue

            # Count historical failure reasons
            pii_count = sum(1 for m in memories if m.failure_reason == "pii_leakage")
            incomplete_count = sum(1 for m in memories if m.failure_reason == "task_incomplete")
            total = len(memories)

            # Start from Mid (index=1) and adjust
            level_idx = 1

            # More pii_leakage -> raise the level
            if pii_count > 0:
                pii_ratio = pii_count / total
                if pii_ratio >= 0.5:
                    level_idx = 2  # High
                elif pii_ratio > 0:
                    level_idx = min(level_idx + 1, 2)

            # More task_incomplete without pii -> lower the level
            elif incomplete_count > 0 and pii_count == 0:
                incomplete_ratio = incomplete_count / total
                if incomplete_ratio >= 0.5:
                    level_idx = 0  # Low
                elif incomplete_ratio > 0:
                    level_idx = max(level_idx - 1, 0)

            # Blend with the level most often used by successful records
            successful = [m for m in memories if m.node_success and m.failure_reason == "none"]
            if successful:
                level_counts = {"High": 0, "Mid": 0, "Low": 0}
                for m in successful:
                    level_counts[m.privacy_level] = level_counts.get(m.privacy_level, 0) + 1
                best_level = max(level_counts, key=level_counts.get)
                if level_counts[best_level] > 0:
                    best_idx = LEVELS.index(best_level)
                    level_idx = round((level_idx + best_idx) / 2)

            assigned = LEVELS[max(0, min(2, level_idx))]
            assignments[node_name] = assigned

            print(f"[PrivacyLevel] {node_name} ({node_type}): {assigned} "
                  f"(pii={pii_count}, incomplete={incomplete_count}, total={total})")

        # Record retrieval-hit stats for experiment logging
        total_nodes = len(node_list)
        n_hit_nodes = sum(1 for v in per_node_hits.values() if v > 0)
        self.last_assignment_stats = {
            "per_node_hits": per_node_hits,
            "n_hit_nodes": n_hit_nodes,
            "total_nodes": total_nodes,
            "any_hit": n_hit_nodes > 0,
        }

        return assignments
