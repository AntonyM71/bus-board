"""Dependency rules, plus the no-network end-to-end run."""
import ast
import contextlib
import io
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
PKG = ROOT / "transport_board"
# Everything the core may import besides itself. Adding to this list is an
# architectural decision: nothing here may touch network, files, screen or clock.
CORE_STDLIB = {"__future__", "dataclasses", "datetime", "enum", "typing"}


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield "." * node.level + (node.module or "")


class DependencyRules(unittest.TestCase):
    def test_core_imports_only_itself_and_pure_stdlib(self):
        files = list((PKG / "core").rglob("*.py"))
        self.assertTrue(files)
        for path in files:
            for name in imports(path):
                ok = name in CORE_STDLIB or name.startswith("transport_board.core")
                self.assertTrue(ok, f"{path.name} imports {name}")

    def test_adapters_never_import_each_other(self):
        files = list((PKG / "adapters").rglob("*.py"))
        self.assertTrue(files)
        for path in files:
            for name in imports(path):
                # A single-dot import stays inside one adapter's own package.
                bad = name.startswith("transport_board.adapters") or name.startswith("..")
                self.assertFalse(bad, f"{path.name} imports {name}")


class EndToEnd(unittest.TestCase):
    def test_fakes_and_console_run_with_no_network_or_keys(self):
        from transport_board.main import main

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main([str(ROOT / "config.example.toml"), "--once"])
        text = out.getvalue()
        self.assertIn("for the", text)  # a headline was chosen
        self.assertIn("indigo", text)
        self.assertIn("CANCELLED", text)
        self.assertNotIn("Leicester", text)  # not a configured destination


if __name__ == "__main__":
    unittest.main()
