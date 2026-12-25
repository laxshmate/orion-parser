"""Language registry — one entry per language: the parse pipelines of its extensions and, when it has a property
graph, its backend (``orionparser.backends``).  The CLI, the engine and the VS Code bridge ask this table and name
no language themselves.

A language is added with one ``register(Language(...))``; see ``orionparser.backends.Backend`` for what a backend
provides.  Entries hold names only: nothing of a language is imported before it is used.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from orionparser.core.pipeline import BasePipeline

# what a language can do (``orion-parser langs --json``)
PARSE, GRAPH, VIEWS, LIST, PROJECT = "parse", "graph", "views", "list", "project"
ANALYZE = "analyze"         # said of a language whose graph is not finished (the others' ``graph`` includes it)


@dataclass(frozen=True)
class Language:
    name: str                                   # "c", "python", "javascript" …
    label: str                                  # in messages
    pipelines: dict[str, tuple[str, str]]       # extension → (module, class) of the parser
    backend: str | None = None                  # "module:Class" of the graph backend; None = parse only
    capabilities: tuple[str, ...] = (PARSE,)
    include_suffixes: tuple[str, ...] = ()      # extensions whose pipeline takes -I / -D
    lenient_lexer: bool = False                 # ``tokens`` asks the parser too: its lexer accepts syntax errors


# the language a file of no registered extension is read as (``graph`` / ``list`` / the engine: headers, …)
DEFAULT_LANGUAGE = "c"

_LANGUAGES: dict[str, Language] = {}
_REGISTRY: dict[str, tuple[str, str]] = {}     # extension → (module_path, class_name), of every language
_BACKENDS: dict[str, Any] = {}                  # language name → backend instance (made on first use)


def register(language: Language) -> None:
    """Add a language.  A name or an extension that is already registered is a ValueError."""
    taken = sorted(set(language.pipelines) & set(_REGISTRY))
    if language.name in _LANGUAGES or taken:
        raise ValueError(f"already registered: {language.name if language.name in _LANGUAGES else taken[0]}")
    _LANGUAGES[language.name] = language
    _REGISTRY.update(language.pipelines)


def unregister(name: str) -> None:
    """Remove a language (tests)."""
    language = _LANGUAGES.pop(name)
    for ext in language.pipelines:
        del _REGISTRY[ext]
    _BACKENDS.pop(name, None)


def languages() -> list[Language]:
    """Every language, in the order of registration."""
    return list(_LANGUAGES.values())


def language_named(name: str) -> Language:
    return _LANGUAGES[name]


def backend_named(name: str) -> Any:
    """The graph backend of a language, or None (parse only)."""
    spec = _LANGUAGES[name].backend
    if spec is None:
        return None
    if name not in _BACKENDS:
        module_name, class_name = spec.split(":")
        _BACKENDS[name] = getattr(importlib.import_module(module_name), class_name)(_LANGUAGES[name])
    return _BACKENDS[name]


def backends() -> list[Any]:
    """The backends of every language that has one, the default language's first."""
    names = sorted((n for n, lang in _LANGUAGES.items() if lang.backend), key=lambda n: n != DEFAULT_LANGUAGE)
    return [backend_named(n) for n in names]


def default_backend() -> Any:
    return backend_named(DEFAULT_LANGUAGE)


_CPP_SUFFIXES = (".C", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx", ".ii", ".cppm", ".ixx")
_JS = ("orionparser.languages.javascript.pipeline", "JavaScriptPipeline")
_TS = ("orionparser.languages.typescript.pipeline", "TypeScriptPipeline")
_C = ("orionparser.languages.c.pipeline", "CPipeline")

register(Language("c", "C", {".c": _C, ".i": _C}, "orionparser.backends.c:CBackend",
                  (PARSE, GRAPH, VIEWS, LIST, PROJECT), include_suffixes=(".c",)))
register(Language("python", "Python", {".py": ("orionparser.languages.python.pipeline", "PythonPipeline")},
                  "orionparser.backends.python:PythonBackend", (PARSE, GRAPH, VIEWS, LIST, PROJECT)))
register(Language("javascript", "JavaScript",
                  {".js": _JS, ".cjs": _JS,
                   ".mjs": ("orionparser.languages.javascript.pipeline", "JavaScriptModulePipeline")},
                  "orionparser.backends.javascript:JavaScriptBackend", (PARSE, LIST, ANALYZE),
                  lenient_lexer=True))
register(Language("typescript", "TypeScript", dict.fromkeys((".ts", ".tsx", ".mts", ".cts"), _TS),
                  lenient_lexer=True))
register(Language("java", "Java", {".java": ("orionparser.languages.java.pipeline", "JavaPipeline")},
                  lenient_lexer=True))
register(Language("cpp", "C++", dict.fromkeys(_CPP_SUFFIXES, ("orionparser.languages.cpp.pipeline", "CppPipeline")),
                  include_suffixes=_CPP_SUFFIXES, lenient_lexer=True))


def get_language(path: Path) -> str | None:
    """Detect language from file extension."""
    ext = path.suffix.lower()
    if path.suffix == ".C":  # Conventional C++ source extension.
        return ".C"
    if ext in _REGISTRY:
        return ext
    return None


def language_of(path: Path) -> Language | None:
    """The registered language of a file, by its extension."""
    ext = get_language(Path(path))
    if ext is None:
        return None
    return next(lang for lang in _LANGUAGES.values() if ext in lang.pipelines)


def unsupported_message(path, language: Language) -> str:
    """What ``analyze`` / ``graph`` / ``list`` say about a file of a language without a property graph, and ``graph``
    about one of a language that has no figures yet."""
    if language.backend is not None:
        return (f"{path}: {language.label} の図 (graph) はまだ対応していない。"
                f"{language.label} でできること: {', '.join(language.capabilities)}")
    return (f"{path} は対応していない言語のファイル ({Path(path).suffix}): {language.label} の解析はまだ対応していない。"
            f"{language.label} でできること: {', '.join(language.capabilities)}")


def get_pipeline(path: Path, *, typescript_options=None, c_includes=(), c_defines=(), ast_shape="estree",
                 source_type="auto") -> BasePipeline:
    """Return the appropriate pipeline for a file.

    source_type: how a JavaScript file is read — "auto" (as Node decides), "script", "commonjs" or "module".
    """
    if source_type not in ("auto", "script", "commonjs", "module"):
        raise ValueError(f"unknown source type: {source_type!r}")
    ext = get_language(path)
    if ext is None:
        supported = ", ".join(sorted(_REGISTRY.keys()))
        raise ValueError(f"Unsupported extension: {path.suffix} (supported: {supported})")

    module_path, class_name = _REGISTRY[ext]
    module = importlib.import_module(module_path)
    pipeline_class = getattr(module, class_name)
    pipeline = pipeline_class.from_path(path)
    if source_type != "auto" and pipeline.__module__ == "orionparser.languages.javascript.pipeline":
        pipeline.source_type = source_type
    if hasattr(pipeline, "ast_shape"):
        pipeline.ast_shape = ast_shape
    if typescript_options is not None and hasattr(pipeline, "syntax_options"):
        pipeline.syntax_options = typescript_options
    if ext in language_of(path).include_suffixes:
        pipeline.include_dirs = tuple(c_includes)
        pipeline.defines = tuple(c_defines)
    return pipeline


def supported_extensions() -> list[str]:
    """Return list of supported file extensions."""
    return sorted(_REGISTRY.keys())
