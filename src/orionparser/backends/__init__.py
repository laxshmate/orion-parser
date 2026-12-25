"""Graph backends: what the CLI and the engine call for a language that has a property graph.

One subclass of ``Backend`` per language, named by ``Language.backend`` in ``orionparser.registry``.  A backend is
made on first use and holds no state of a run (``analysis`` returns the state of one ``analyze``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orionparser.registry import get_pipeline


def pipeline_for(path, args):
    """The parser of a file, set up from the command line."""
    return get_pipeline(path, typescript_options=getattr(args, "tsconfig", None),
                        c_includes=getattr(args, "include_dirs", ()), c_defines=getattr(args, "defines", ()),
                        ast_shape=getattr(args, "ast_shape", "estree"),
                        source_type=getattr(args, "source_type", "auto"))


@dataclass
class Unit:
    """What ``analyze`` got from one file: its JSON entry and what it adds to the cross-file summary."""
    output: dict[str, Any]
    functions: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    call_details: list = field(default_factory=list)
    variables: dict = field(default_factory=dict)
    flows: list = field(default_factory=list)


class Analysis:
    """One ``analyze`` run over the files of one language."""

    not_joined: str | None = None       # why the merged summary of a folder joins nothing across the files

    def __init__(self) -> None:
        self.failures = 0       # files that could not be analyzed (exit code 1)

    def analyze(self, path: Path, want_ct: bool, want_df: bool, want_sym: bool) -> Unit | None:
        """One file; None (with the message already on stderr) if it cannot be analyzed."""
        raise NotImplementedError

    def finish(self) -> dict[str, Any] | None:
        """After the last file of a folder: ``{functions, calls, call_details}`` found across the files (joined
        graph), or None when the files' own results are all there is."""
        return None


class Backend:
    """The graph side of one language.  Override what the language has; ``Language.capabilities`` says it."""

    graph_suffixes: tuple[str, ...] = ()    # the files ``graph`` / ``list`` / ``workspace/list`` take
    view_kinds: tuple[str, ...] = ()        # ``graph --kind``
    list_kinds: tuple[str, ...] = ()        # ``list --kind`` (``all`` is added by the CLI)
    engine_kinds: tuple[str, ...] = ()      # ``graph/build`` kinds
    engine = None                           # the language whose engine graph serves these files (None: this one)
    engine_positions = True                 # ``resolve/symbol`` / ``resolve/blockRange`` can read the engine graph
    says_left_out = False                   # ``list`` of a folder says when it lists another language's files only

    def __init__(self, language) -> None:
        self.language = language

    # ---------------------------------------------------------------- command line
    def add_arguments(self, command: str, parser) -> None:
        """Options of this language only, for the ``analyze`` / ``graph`` / ``list`` sub-command."""

    def claims(self, args, path: Path) -> bool:
        """Should ``graph`` / ``list`` of ``path`` (``--lang auto``) take this language?  Asked of every language
        but the default one, which takes what nobody claims."""
        from orionparser.registry import default_backend

        if path.is_file():
            return path.suffix in self.graph_suffixes
        if not path.is_dir():
            return False
        found = {p.suffix for p in _files_below(path)}
        return bool(found & set(self.graph_suffixes)) and not found & set(default_backend().graph_suffixes)

    def graph_command(self, args) -> None:
        raise NotImplementedError

    def list_command(self, args) -> None:
        raise NotImplementedError

    def analysis(self, args, files: list[Path]) -> Analysis:
        raise NotImplementedError

    # ---------------------------------------------------------------- VS Code bridge
    def bridge_file(self, command: str, path: str, result) -> dict[str, Any] | None:
        """The payload of a ``vscode_bridge`` command read from this language's graph, or None (the bridge then
        uses the earlier analysis of the parsed tree)."""
        return None

    def bridge_folder(self, path: Path, files: list[Path]) -> tuple[dict[str, Any], set[Path]] | None:
        """``vscode_bridge calltree <folder>``: (the call tree across this language's files, those files), or None."""
        return None

    # ---------------------------------------------------------------- engine
    def engine_symbols(self, server, graph, rel: str) -> list[dict[str, Any]] | None:
        """``document/symbols`` read from this language's graph, or None (the server reads the shared shape)."""
        return None

    def engine_initialize(self, server) -> None:
        """``initialize`` of the engine (e.g. choose a preprocessor; add to ``server.warnings``)."""

    def engine_graph(self, server, rel: str, path: Path, defines: tuple[str, ...]):
        """The graph of one file (``server`` keeps the cache); analysis failures raise ``RpcError``."""
        raise NotImplementedError

    def engine_merge(self, graphs: list):
        """The graphs of several files joined into one project (call trees)."""
        raise NotImplementedError

    def engine_view(self, graph, kind: str, symbol, **options):
        """One figure of ``graph/build`` (``views.ViewError`` when it cannot be drawn)."""
        raise NotImplementedError

    def engine_list(self, server, kind: str, names: list[str], include_system: bool = False) -> dict[str, Any]:
        """``workspace/list`` of files of this language."""
        raise NotImplementedError

    def engine_cache_info(self, server) -> dict[str, Any]:
        return {"memory": True, "disk": False}

    def engine_invalidate(self, server, path: Path | None) -> int | None:
        """Drop the disk cache of ``path`` (None: all of it); the number removed, or None without a disk cache."""
        return None


def _files_below(folder: Path):
    """The files of a folder outside hidden folders and ``__pycache__``."""
    for p in folder.rglob("*"):
        if p.is_file() and not any(part.startswith(".") or part == "__pycache__"
                                   for part in p.relative_to(folder).parts):
            yield p
