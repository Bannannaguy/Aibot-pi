"""Knox plug-in modules.

By default every `.py` file in this folder (except `_...` template files and
`base.py`) is loaded automatically. Explicit mode can import selected files
through `Module_start()` / `Module_stop()` instead. A module file exports a
`MODULE` instance based on `KnoxModule`.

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


def register_module(module):
    """Add one module instance (or class) to the registry explicitly."""
    if isinstance(module, type) and issubclass(module, KnoxModule):
        module = module()
    if not isinstance(module, KnoxModule):
        raise TypeError("module must be a KnoxModule instance or class")
    if not module.name or module.name == "unnamed_module":
        module.name = module.__class__.__name__.lower()
    _registry[module.name] = module
    return module


def import_module_file(stem):
    """Explicitly import one module file by its stem and return its MODULE."""
    stem = str(stem).strip()
    if not stem:
        raise ValueError("module name cannot be empty")
    imported = importlib.import_module(f"{__name__}.{stem}")
    instance = getattr(imported, "MODULE", None)
    if instance is None:
        raise RuntimeError(f"module {stem} has no MODULE instance")
    return register_module(instance)


def _resolve_module(module):
    if isinstance(module, str):
        found = _registry.get(module)
        if found is None:
            found = import_module_file(module)
        return found
    return register_module(module)


def start_module(module, app=None):
    """Set up and start one module explicitly; returns its status dict."""
    instance = _resolve_module(module)
    if app is not None:
        instance.setup(app)
    elif instance.app is None:
        # Allow modules that do not need the backend to start without an app.
        pass
    if not getattr(instance, "started", False):
        instance.start()
    return instance.status()


def stop_module(module):
    """Stop one explicit module; returns its status dict."""
    instance = _resolve_module(module)
    if getattr(instance, "started", False):
        try:
            instance.stop()
        finally:
            instance.started = False
    return instance.status()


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
    load_modules()
    for module in enabled_modules():
        try:
            # setup() gives the module access to the Knox backend, then start()
            # lets it begin running (threads, hardware, etc.).
            start_module(module, app)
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
