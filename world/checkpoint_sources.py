"""Source-checkout dependencies of the two resumable simulation boundaries."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import tokenize
from pathlib import Path


LOCAL_PACKAGES = ("world", "desktop", "scripts", "studio_routes")
ROOTS = {
    "terrain": {
        "world.override": ("_simulate_terrain", "_hold_terrain"),
        "world.stage_checkpoint": ("terrain_inputs", "capture_terrain", "_resume_terrain"),
    },
    "simulation": {
        "world.override": ("_simulate_world",),
        "world.stage_checkpoint": ("head_inputs", "capture", "_resume"),
    },
}
# Only solvers first run at a known boundary can be left out of a prefix.
# A helper shared across stages, or any newly reached module, stays in every
# key. Keep scanning imports even from later solvers: a helper can be shared.
FIRST_USE = {
    "world.climate": "clim", "world.glaciation": "glacial",
    "world.hydrology": "hyd", "world.tides": "hyd", "world.settled_water": "hyd",
    "world.channel_wander": "hyd", "world.river_course": "hyd", "world.surface": "surface",
    # A flat river overlay cannot affect the globe's pre-water solvers.
    "world.flat_atlas": "hyd", "world.flat_relief_tiles": "hyd",
    "world.resources": "resources", "world.civilization": "civ",
    "world.fantasy": "fant", "world.settlement": "settle",
}
FIRST_SYMBOL_USE = {
    ("world.map_tiles", "_drawn_parts"): "hyd",
    # Release notes and epoch declarations are publication metadata. Stage
    # keys bind the effective ground epoch separately in _prefix_code.
    ("world.build_stamp", "<init>"): "resources",
}
BOUNDARIES = {"terrain": ("tec", "clim", "glacial", "hyd", "surface", "resources"),
              "simulation": ("civ", "fant", "settle")}


def prefix(code, stage):
    """Select the prefix without losing the processor and runtime qualification."""
    if not code.startswith("stage-source-v1:"):
        return code  # full-source fallback, installed build or unqualified GPU
    marker, family, version, bundle, runtime = code.split(":", 4)
    stages = BOUNDARIES[family]
    if len(bundle) != len(stages) * 64:
        return code
    offset = stages.index(stage) * 64
    return ":".join((marker, family, version, bundle[offset:offset + 64], runtime))


DECLARATIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
IMPORTS = (ast.Import, ast.ImportFrom)


class UnknownSource(OSError):
    """Fall back to the complete code identity where dependencies are opaque."""


class _Module:
    def __init__(self, path):
        self.path = path
        try:
            self.content = path.read_bytes()
            self.encoding = tokenize.detect_encoding(io.BytesIO(self.content).readline)[0]
            self.tree = ast.parse(self.content, filename=str(path))
        except (SyntaxError, UnicodeError) as error:
            raise UnknownSource(str(error)) from error
        self.definitions = {node.name: node for node in self.tree.body if isinstance(node, DECLARATIONS)}
        self.imports = [node for node in self.tree.body if isinstance(node, IMPORTS)]
        self.initializers = [node for node in self.tree.body if not isinstance(node, (*DECLARATIONS, *IMPORTS))]
        self.lines = self.content.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")

    def bytes_for(self, nodes):
        for node in nodes:
            start = min([node.lineno, *(item.lineno for item in getattr(node, "decorator_list", ()))])
            yield b"\n".join(self.lines[start - 1:node.end_lineno])


class _Closure:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.modules = {}
        self.paths = {}
        self.seen = set()
        self.pieces = {}

    def path(self, name):
        if name not in self.paths:
            self.paths[name] = self._path(name)
        return self.paths[name]

    def _path(self, name):
        if not name:
            return None
        bits = name.split(".")
        if any(not part.isidentifier() for part in bits):
            raise UnknownSource(name)
        if len(bits) > 1 and bits[0] not in LOCAL_PACKAGES:
            return None
        candidate = self.root.joinpath(*bits)
        for file in (candidate.with_suffix(".py"), candidate / "__init__.py"):
            if file.is_file() and (file.suffix == ".py" and file.name != "__init__.py"
                                   or bits[0] in LOCAL_PACKAGES):
                if file.absolute() != file.resolve():
                    raise UnknownSource(str(file))
                return file
        return None

    def include(self, module, symbol=None):
        key = (module, symbol)
        if key in self.seen:
            return
        self.seen.add(key)
        path = self.path(module)
        if path is None:
            if module.split(".")[0] in LOCAL_PACKAGES:
                raise UnknownSource(module)
            return
        source = self.modules.get(module)
        if source is None:
            source = self.modules[module] = _Module(path)
        if "." in module:
            parent = module.rsplit(".", 1)[0]
            if self.path(parent):
                self.include(parent, "<init>")
        if symbol is None:
            # A module passed around as a value can be used through any
            # attribute. Its whole tree and every import are dependencies.
            self.pieces[(module, "*")] = source.content
            self.scan(module, source, [source.tree], all_imports=True)
            return
        self.include_initializers(module, source)
        if symbol == "<init>":
            return
        definition = source.definitions.get(symbol)
        if definition is not None:
            self.remember(module, symbol, source, [definition])
            self.scan(module, source, [definition])
        else:
            # Attributes may be constants, re-exports or module __getattr__.
            self.scan(module, source, [], referenced={symbol})
            if "__getattr__" in source.definitions:
                self.include(module, "__getattr__")

    def remember(self, module, symbol, source, nodes):
        self.pieces[(module, symbol)] = b"\n".join(source.bytes_for(nodes))

    def include_initializers(self, module, source):
        key = (module, "<init>")
        if key not in self.pieces:
            self.remember(module, "<init>", source, source.initializers)
            self.pieces[(module, "<encoding>")] = source.encoding.encode()
            self.scan(module, source, source.initializers)

    def scan(self, module, source, nodes, *, referenced=None, all_imports=False):
        names = set(referenced or ())
        attrs = {}
        bare = set(referenced or ())
        local_imports = []
        for root in nodes:
            pending = [(root, None)]
            while pending:
                node, parent = pending.pop()
                pending.extend((child, node) for child in ast.iter_child_nodes(node))
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    names.add(node.id)
                    if isinstance(parent, ast.Attribute) and parent.value is node:
                        attrs.setdefault(node.id, set()).add(parent.attr)
                    else:
                        bare.add(node.id)
                elif isinstance(node, IMPORTS):
                    local_imports.append(node)
                elif isinstance(node, ast.Call):
                    method = node.func
                    if isinstance(method, ast.Name) and method.id == "globals":
                        self.include(module)
                    if (isinstance(method, ast.Name) and method.id in {"__import__", "import_module", "eval", "exec"}
                            or isinstance(method, ast.Attribute)
                            and method.attr in {"import_module", "spec_from_file_location", "exec_module"}):
                        raise UnknownSource("Dynamic import in " + module)
        for name in names & source.definitions.keys():
            self.include(module, name)
        reached_imports = []
        for statement in [*source.imports, *local_imports]:
            # Local imports in a reached function execute even if a result
            # is unused. Global aliases omitted here only belong to other stages.
            executed = all_imports or statement in local_imports
            package = module if source.path.name == "__init__.py" else module.rsplit(".", 1)[0] if "." in module else ""
            if isinstance(statement, ast.ImportFrom):
                target = statement.module or ""
                if statement.level:
                    try:
                        target = importlib.util.resolve_name("." * statement.level + target, package)
                    except ImportError as error:
                        raise UnknownSource(str(error)) from error
            if isinstance(statement, ast.ImportFrom) and target == "__future__":
                reached_imports.append(statement)
                continue
            for alias in statement.names:
                binding = alias.asname or alias.name.split(".", 1)[0]
                if not executed and binding not in names and binding != "*":
                    continue
                if isinstance(statement, ast.ImportFrom) and target == "importlib" and alias.name == "import_module":
                    raise UnknownSource("Dynamic import in " + module)
                reached_imports.append(statement)
                if binding == "*":
                    if self.path(target):
                        raise UnknownSource("Wildcard import of " + target)
                    continue
                if isinstance(statement, ast.Import):
                    child = alias.name
                else:
                    child = (target + "." + alias.name) if target else alias.name
                    if not self.path(child):
                        self.include(target, alias.name)
                        continue
                if (binding in bare or not attrs.get(binding)
                        or isinstance(statement, ast.Import) and "." in child and not alias.asname):
                    self.include(child)
                else:
                    for attribute in attrs[binding]:
                        self.include(child, attribute)

        if reached_imports:
            # Bind the relative order of the reached imports without
            # coupling an unused import in another stage to this one.
            imports = list(dict.fromkeys(reached_imports))
            encoded = b"\n".join(source.bytes_for(imports))
            label = "imports:" + hashlib.sha256(encoded).hexdigest()
            self.pieces[(module, label)] = encoded

    def digest(self, family):
        # One walk and one hash per reached source fragment. Each checkpoint
        # gets the accumulated digest through its own solver, including all
        # previous solvers. No second AST traversal on the review path.
        stages = BOUNDARIES[family]
        groups = {stage: hashlib.sha256() for stage in stages}
        for (module, symbol), content in sorted(self.pieces.items()):
            first = FIRST_SYMBOL_USE.get((module, symbol), FIRST_USE.get(module, stages[0]))
            if first not in groups:
                if family == "terrain":
                    continue  # a peoples solver reached through a shared import
                first = stages[0]
            groups[first].update(f"{module}:{symbol}:".encode())
            groups[first].update(hashlib.sha256(content).digest())
        digest = hashlib.sha256()
        result = []
        for group in groups.values():
            digest.update(group.digest())
            result.append(digest.hexdigest())
        return "".join(result)


def identity(root, stage):
    closure = _Closure(root)
    for module, symbols in ROOTS[stage].items():
        if not closure.path(module):
            raise UnknownSource(module)
        for symbol in symbols:
            closure.include(module, symbol)
    return closure.digest(stage)
