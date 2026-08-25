import os
from langchain_openai import ChatOpenAI
from langchain_core.runnables import RunnableConfig
from orchestrator.config import Configuration
from orchestrator.prompt import PLAN_PROMPT_ONESHOT
from agents.node_registry import NODE_REGISTRY
from agents.platform_templates import get_platform_template

API_KEY = os.getenv("OPENAI_API_KEY")

ORCHESTRATOR_DIR = os.path.dirname(os.path.abspath(__file__))


class MermaidOrchestrator:
    def __init__(self, config: RunnableConfig):
        self.config = Configuration.from_runnable_config(config)
        self.llm = ChatOpenAI(
            model=self.config.orchestrator_model,
            api_key=API_KEY,
            temperature=1
        )

    def _load_initial_mermaid(self):
        with open(os.path.join(ORCHESTRATOR_DIR, "init.mmd"), "r") as f:
            return f.read()

    @staticmethod
    def _extract_fenced_graph(content: str):
        """Fallback: pull the graph out of a ```mermaid fence.

        Some models honour the <mermaid_workflow> tag; others reliably ignore it and emit the
        very same graph inside a markdown fence instead. Rejecting that response would measure
        format compliance rather than planning quality, so accept any fenced block whose body
        is a mermaid graph.
        """
        import re
        for m in re.finditer(r"```(?:mermaid)?\s*\n(.*?)```", content, re.DOTALL):
            body = m.group(1).strip()
            if re.match(r"^(graph|flowchart)\s", body):
                return body
        return None

    def extract_mermaid(self, content: str):
        if "<mermaid_workflow>" not in content or "</mermaid_workflow>" not in content:
            fenced = self._extract_fenced_graph(content)
            if fenced is not None:
                print("[Planner] no <mermaid_workflow> tag; recovered graph from a ```mermaid fence")
                return fenced
            print(f"[DEBUG] LLM response missing <mermaid_workflow> tag AND no fenced graph. "
                  f"Response:\n{content[:1000]}")
            raise ValueError("planner response missing <mermaid_workflow> tag")
        final_content = content.split("<mermaid_workflow>")[1].split("</mermaid_workflow>")[0]
        final_content = final_content.strip()
        if final_content.startswith("```"):
            final_content = final_content[3:]
        if final_content.endswith("```"):
            final_content = final_content[:-3]
        final_content = final_content.strip()
        if final_content.startswith("mermaid"):
            # A ```mermaid fence nested inside the tag leaves a leading "mermaid" token.
            final_content = final_content[len("mermaid"):]
        return final_content.strip()

    @staticmethod
    def _plan_defects(graph: str):
        """Why the extracted graph would not execute — empty list means it will.

        extract_mermaid only proves a graph-shaped blob was returned. A graph whose node lines
        don't match `NODE1["subquery"]` still converts, still emits builder.add_node lines from
        its `class` lines, and only dies much later with the queries missing. Catch it at plan
        time so the retry loop can resample instead.
        """
        from converter.converter import MermaidConverter
        c = MermaidConverter()
        try:
            c.convert(graph)
        except Exception as e:
            return [f"converter raised {type(e).__name__}: {e}"]
        nodes = c.get_node_list()
        defects = []
        if not nodes:
            defects.append('no executable nodes (node lines must look like NODE1["subquery"])')
        untyped = [n for n, t, _ in nodes if t == "Unknown"]
        if untyped:
            defects.append(f"nodes with no `class <NAME> <NodeType>` line: {untyped}")
        if c.START_NODE_NAME is None or c.END_NODE_NAME is None:
            defects.append("missing START or END node")

        # Every edge endpoint must be a node that actually got declared, or langgraph's
        # builder.compile() dies with "Found edge ending at unknown node". Mermaid ids are
        # case-sensitive and planners sometimes typo the casing.
        import re as _re
        declared = set(c.mapping)
        declared.update(n for n in (c.START_NODE_NAME, c.END_NODE_NAME) if n)
        dangling = set()
        for line in graph.strip().split("\n"):
            line = line.strip()
            if line.startswith("class"):          # covers both `class` and `classDef`
                continue
            if "-->" not in line and "---" not in line:
                continue
            m = _re.match(r"(\w+)\s*(?:-->|---)\s*(\w+)", line)
            if m:
                dangling |= {e for e in m.groups() if e not in declared}
        if dangling:
            defects.append(f"edges reference undeclared nodes: {sorted(dangling)}")

        # A `class` line for a node that was never declared makes builder.add_node() a node with
        # no subquery — it executes with an empty query instead of crashing.
        orphan_classes = sorted(set(c.node_types) - set(c.mapping))
        if orphan_classes:
            defects.append(f"`class` lines for undeclared nodes: {orphan_classes}")
        return defects

    def plan_oneshot(self, user_instruction: str, axtree: str, platform: str = "generic",
                     max_attempts: int = 5):
        """Plan, retrying when the LLM omits the <mermaid_workflow> tag.

        The planner runs at temperature=1 and occasionally answers with prose instead of the
        tagged block. Without a retry that single sampling fluke loses the whole task, so
        resample instead of dying.
        """
        initial_mermaid = self._load_initial_mermaid()
        pt = get_platform_template(platform)
        prompt = PLAN_PROMPT_ONESHOT.format(
            init_workflow=initial_mermaid,
            user_instruction=user_instruction,
            axtree=axtree,
            list_of_building_nodes=NODE_REGISTRY,
            planner_subquery_examples=pt["planner_subquery_examples"],
        )
        for attempt in range(1, max_attempts + 1):
            response = self.llm.invoke(prompt)
            try:
                graph = self.extract_mermaid(response.content)
            except ValueError:
                if attempt == max_attempts:
                    raise
                print(f"[Planner] attempt {attempt}/{max_attempts} produced no mermaid block — resampling")
                continue
            defects = self._plan_defects(graph)
            if not defects:
                if attempt > 1:
                    print(f"[Planner] accepted on attempt {attempt}/{max_attempts}")
                return graph
            if attempt == max_attempts:
                raise ValueError(f"planner produced an unexecutable graph after {max_attempts} "
                                 f"attempts: {'; '.join(defects)}")
            print(f"[Planner] attempt {attempt}/{max_attempts} graph unexecutable "
                  f"({'; '.join(defects)}) — resampling")
