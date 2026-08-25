import os
import re
from typing import Dict, List
from converter.template import template, run_template


class MermaidConverter:
    def __init__(self):
        self.node_code = []
        self.edge_code = []
        # Mapping: key:node name, value:subquery
        self.mapping = {}
        # Mapping: key:node name, value:node type (e.g. "RetrieveNode")
        self.node_types = {}
        self.START_NODE_NAME = None
        self.END_NODE_NAME = None

    def _add_node(self, line: str) -> None:
        pattern = r'(\w+)\["([^"]+)"\]'
        match = re.match(pattern, line)
        if match:
            node_name = match.group(1)
            subquery = match.group(2)
            # The label's case is cosmetic in mermaid: planners write START["Start"] as readily
            # as START["START"]. Comparing exactly let "Start" through as a real node with no type.
            label = subquery.strip().upper()
            if label == "START":
                self.START_NODE_NAME = node_name
            elif label == "END":
                self.END_NODE_NAME = node_name
            else:
                self.mapping[node_name] = subquery

    def _generate_node(self, line: str) -> None:
        # `class NODE1 RetrieveNode;` — mermaid allows the trailing semicolon and the planner
        # sometimes emits it. Left in, it lands verbatim in the generated graph.py and makes it
        # a SyntaxError, killing the whole task.
        node_name = line.split(' ')[1].strip().rstrip(';')
        node_type = line.split(' ')[2].strip().rstrip(';')
        self.node_types[node_name] = node_type
        self.node_code.append(f"builder.add_node('{node_name}', create_node_with_name({node_type}, '{node_name}'))")

    def _generate_edges(self, line: str) -> None:
        pattern = r'(\w+)\s*(?:-->|---)\s*(\w+)'
        match = re.match(pattern, line)

        if match:
            from_node = match.group(1)
            to_node = match.group(2)
            if from_node == self.START_NODE_NAME:
                self.edge_code.append(f"builder.add_edge(START, '{to_node}')")
            elif to_node == self.END_NODE_NAME:
                self.edge_code.append(f"builder.add_edge('{from_node}', END)")
            else:
                self.edge_code.append(f"builder.add_edge('{from_node}', '{to_node}')")

    def _classfy_line(self, line: str) -> str:
        line = line.strip()
        if line.startswith('%%') or line.startswith('flowchart'):
            return "other"
        if line.startswith('classDef'):
            return "style"
        if line.startswith('class '):
            return "assignment"
        if '-->' in line or '---' in line:
            return "edge"
        if re.match(r'^\w+[\[\(\{]', line):
            return "node"
        return "other"

    def convert(self, mermaid_str: str) -> str:
        # Reset state for fresh conversion
        self.node_code = []
        self.edge_code = []
        self.mapping = {}
        self.node_types = {}
        self.START_NODE_NAME = None
        self.END_NODE_NAME = None
        self.node_code.append("# Add nodes")
        self.edge_code.append("# Add edges")
        mermaid_lines = mermaid_str.strip().split('\n')
        for raw_line in mermaid_lines:
            line = raw_line.strip()
            line_type = self._classfy_line(line)
            if line_type == "node":
                self._add_node(line)
            elif line_type == "edge":
                self._generate_edges(line)
            elif line_type == "assignment":
                self._generate_node(line)
        # Fill the template
        node_code = "\n".join(self.node_code)
        edge_code = "\n".join(self.edge_code)
        return template.format(
            node_code=node_code,
            edge_code=edge_code
        )

    def save_to_file(self, graph_mermaid: str, file_path: str) -> None:
        code = self.convert(graph_mermaid)
        with open(file_path, 'w') as f:
            f.write(code)

    def get_queries(self) -> Dict[str, str]:
        return self.mapping

    def get_node_list(self) -> List[tuple]:
        """Return [(node_name, node_type, subquery), ...] — the authoritative parsed result."""
        result = []
        for name, subquery in self.mapping.items():
            node_type = self.node_types.get(name, "Unknown")
            result.append((name, node_type, subquery))
        return result

    def save_run_script(self, file_path: str, workspace: str) -> None:
        # Use forward slashes to avoid escape character issues (e.g. \0 = null)
        workspace = workspace.replace("\\", "/")
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")
        with open(file_path, 'w') as f:
            f.write(run_template.format(workspace=workspace, project_root=project_root))
