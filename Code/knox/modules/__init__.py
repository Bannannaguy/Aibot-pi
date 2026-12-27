"""Auto-discovered Knox modules.

Every `.py` file in this folder (except `_...` template files and `base.py`)
is loaded automatically. A module file exports a `MODULE` instance based on
`KnoxModule`.

This is similar to how Modulino modules plug into the same connector: each
file follows the same pattern, and the main program finds them without a
hand-written list of imports.
"""

import importlib
from pathlib import Path

from .base import KnoxModule

# Path(__file__).resolve().parent is the folder containing this file, i.e.
# Code/knox/modules/. We search this folder for module files.
MODULES_DIR = Path(__file__).resolve().parent

# Loaded modules, stored as {module_name: module_instance}. It starts empty and
# is filled by load_modules() / initialize_modules().
_registry = {}


def discover_modules():
    """Import module files and return {name: module_instance}."""
    found = {}
    # glob("*.py") finds every .py file in the modules folder. sorted() gives a
    # predictable order, which makes startup logs easier to read.
    for path in sorted(MODULES_DIR.glob("*.py")):
        stem = path.stem  # file name without ".py", e.g. "piper_tts"
        # Files starting with "_" are templates/private helpers. base.py holds
        # the KnoxModule class and __init__.py is this file, so skip those too.
        if stem.startswith("_") or stem in {"base", "__init__"}:
            continue
        try:
            # importlib imports a file by its dotted package name at runtime.
            # __name__ is "knox.modules", so this imports "knox.modules.piper_tts".
            imported = importlib.import_module(f"{__name__}.{stem}")
        except Exception as exc:
            # One broken module should not stop Knox or the other modules.
            print(f"Warning: could not load module {stem}: {exc}")
            continue

        # Each module file is expected to create one object named MODULE.
        instance = getattr(imported, "MODULE", None)
        if instance is None:
            print(f"Warning: module {stem} has no MODULE instance")
            continue

        # Be forgiving: allow either `MODULE = MyModule()` or `MODULE = MyModule`.
        if isinstance(instance, type) and issubclass(instance, KnoxModule):
            instance = instance()
        if not isinstance(instance, KnoxModule):
            print(f"Warning: module {stem} MODULE must be a KnoxModule")
            continue

        # If the module did not set a name, use its filename instead.
        if not instance.name or instance.name == "unnamed_module":
            instance.name = stem
        found[instance.name] = instance
    return found


def load_modules():
    """Discover modules and replace the current registry with them."""
    global _registry
    _registry = discover_modules()
    # Return a copy so callers cannot accidentally change our internal _registry.
    return dict(_registry)


def get_module(name):
    """Return one loaded module by name, or None if it is not loaded."""
    return _registry.get(name)


def list_modules():
    """Return status dictionaries for all loaded modules (JSON-friendly)."""
    return [module.status() for module in _registry.values()]


def enabled_modules():
    return [
        module
        for module in _registry.values()
        # getattr(..., True) defaults to True when a module has no enabled flag.
        if getattr(module, "enabled", True)
    ]


def initialize_modules(app):
    """Load, set up, and start all enabled modules."""
    modules = load_modules()
    for module in enabled_modules():
        try:
            # setup() gives the module access to the Knox backend, then start()
            # lets it begin running (threads, hardware, etc.).
            module.setup(app)
            module.start()
        except Exception as exc:
            # A failed module is reported, but the rest of Knox keeps running.
            print(f"Warning: module {module.name} failed to start: {exc}")
    names = [module.name for module in enabled_modules()]
    print(f"Modules: {', '.join(names) if names else 'none'}")
    return list_modules()


def shutdown_modules():
    """Stop all started modules."""
    for module in _registry.values():
        if getattr(module, "started", False):
            try:
                module.stop()
            except Exception as exc:
                print(f"Warning: module {module.name} failed to stop: {exc}")
            finally:
                # finally runs even if stop() raised an error, so the state is
                # always marked as stopped.
                module.started = False
