"""A C preprocessor (C17, GNU cpp 11 compatible) written in Python.

Note: ``cpp`` here means the *C PreProcessor*.  It has nothing to do with the C++ language support
in ``orionparser.languages.cpp``.

    from orionparser.languages.c.cpp import Preprocessor, TargetProfile, PreprocessError
    pp = Preprocessor(profile=TargetProfile.load(dir), include_dirs=[...], defines=["X=1"])
    r = pp.preprocess("file.c")
    r.text        # what ``cpp -E`` prints (line markers included)
    r.tokens      # the tokens of r.text with their origin (file/line/col, macro expansions)

No external tool is needed: with a :class:`TargetProfile` (predefined macros + a copy of the system
headers, see tools/conformance/make_c_target.py) system headers are read from the sysroot.
"""
from .lexer import lex_text
from .preprocessor import (Branch, Conditional, Diagnostic, FileRecord, Include, MacroDef, PreprocessError,
                           Preprocessor, Result, clear_cache)
from .target import SystemDir, TargetProfile
from .tokens import Expansion, SourceRef, Token

__all__ = ["Preprocessor", "TargetProfile", "PreprocessError", "Result", "Token", "Expansion", "MacroDef",
           "Branch", "Conditional", "Include", "Diagnostic", "FileRecord", "SourceRef", "SystemDir", "lex_text",
           "clear_cache"]
