"""Static regression guard ensuring all AI / Python synthetic diagram generators stay removed."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/psasp-powerflow/scripts"
FORBIDDEN_IMPORTS = {"matplotlib", "reportlab", "plotly", "seaborn", "cairosvg", "graphviz", "networkx", "pydot"}
FORBIDDEN_CALL_ATTRS = {"ImageDraw"}
SVG_VALIDATORS = {"deliver.py", "route.py", "powsybl.py"}


class NoSyntheticDiagrams(unittest.TestCase):
    def test_diagrams_module_is_deleted(self):
        self.assertFalse((SCRIPTS / "pfkit/reporting/diagrams.py").exists())

    def test_no_forbidden_plotting_imports_or_synthetic_svg_literals(self):
        for py_file in sorted(SCRIPTS.rglob("*.py")):
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{py_file}: forbidden import {top}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{py_file}: forbidden import from {top}")
                    if top == "PIL":
                        for alias in node.names:
                            self.assertNotIn(alias.name, FORBIDDEN_CALL_ATTRS, f"{py_file}: forbidden PIL.{alias.name}")
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if py_file.name not in SVG_VALIDATORS:
                        lowered = node.value.lower()
                        self.assertNotIn("<svg", lowered, f"{py_file}: synthetic SVG literal found")
                        self.assertNotIn("</svg>", lowered, f"{py_file}: synthetic SVG literal found")
            self.assertNotIn("from .reporting import diagrams", source, py_file)
            self.assertNotIn("import pfkit.reporting.diagrams", source, py_file)
            for fn in ("protection_map", "short_circuit_map", "coordination_curves"):
                self.assertNotIn(f"diagrams.{fn}", source, py_file)
