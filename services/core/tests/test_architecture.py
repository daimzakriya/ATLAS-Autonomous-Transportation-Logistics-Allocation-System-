"""Module boundaries: a module may call another module's `service` (and read its `models` for joins), but never
its router, handlers or schemas - those are private to the owning module. Keeps extraction to services feasible."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1] / "roados" / "modules"
PRIVATE = {"router", "handlers", "schemas"}


def test_modules_do_not_import_other_modules_private_parts():
    violations = []
    for f in ROOT.rglob("*.py"):
        owner = f.relative_to(ROOT).parts[0]
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("roados.modules."):
                parts = node.module.split(".")
                target = parts[2]
                sub = parts[3] if len(parts) > 3 else None
                names = {a.name for a in node.names}
                if target != owner and (sub in PRIVATE or names & PRIVATE):
                    # identity schemas' password policy is shared deliberately
                    if not (target == "identity" and sub == "schemas" and names <= {"_strong", "TokenPair", "UserOut"}):
                        violations.append(f"{f.name}: {node.module} {names}")
    assert not violations, violations


def test_every_emitted_event_is_in_the_catalog():
    from roados.platform.event_catalog import CATALOG

    emitted = set()
    for f in (ROOT.parent).rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "emit" and len(node.args) >= 2:
                if isinstance(node.args[1], ast.Constant):
                    emitted.add(node.args[1].value)
    assert emitted and emitted <= set(CATALOG), emitted - set(CATALOG)


def test_extracted_services_boot_standalone():
    """The tracking service and worker run in their own processes: their ORM mappers must resolve on their own."""
    import subprocess
    import sys

    code = ("from roados.app import create_tracking_app; create_tracking_app(); "
            "from sqlalchemy.orm import configure_mappers; configure_mappers(); "
            "from roados.worker import default_jobs; print(len(default_jobs()))")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)  # noqa: S603 - fixed command
    assert r.returncode == 0, r.stderr[-2000:]
