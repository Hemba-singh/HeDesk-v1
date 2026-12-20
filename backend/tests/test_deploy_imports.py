"""Static guard: route modules must import modules they use.

core.__all__ excludes module objects, so `from core import *` does NOT
provide os/re/secrets/resend/etc. Using them without an explicit import
is a runtime NameError (this crashed a deploy on 2026-12-20).
"""
import ast
import builtins
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def _core_star_names():
    tree = ast.parse((BACKEND / "core.py").read_text())
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            continue  # modules are excluded from core.__all__
        if isinstance(node, ast.ImportFrom):
            names.update(a.asname or a.name for a in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def test_no_undefined_names_in_backend():
    core_star = _core_star_names()
    problems = []
    for path in sorted(BACKEND.rglob("*.py")):
        if "tests" in path.parts or path.name == "server_old.py":
            continue
        tree = ast.parse(path.read_text())
        defined = set(dir(builtins)) | {"__file__", "__name__"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                defined.update((a.asname or a.name).split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    defined.update(core_star if a.name == "*" else {a.asname or a.name})
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(node.name)
                if hasattr(node, "args"):
                    args = node.args
                    for a in list(args.args) + list(args.kwonlyargs) + list(getattr(args, "posonlyargs", [])):
                        defined.add(a.arg)
                    if args.vararg:
                        defined.add(args.vararg.arg)
                    if args.kwarg:
                        defined.add(args.kwarg.arg)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                defined.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                defined.add(node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in defined:
                problems.append(f"{path.relative_to(BACKEND)}:{node.lineno} {node.id}")
    assert not problems, "Undefined names (missing imports?):\n" + "\n".join(problems)
