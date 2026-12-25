"""Recognize implementation-reserved syntax emitted by GNU system headers."""
import re

# Only tokens under a preprocessor line marker with flag 3 enter this adapter.
_ALIASES = {
    # Clang 18 TokenKinds.def: every ALIAS of a C keyword (the alternate spellings `__x` / `__x__`), and the
    # implementation keywords Clang has in C (`__thread`, `__int128`, `__extension__` below …).  They are
    # keywords in every mode (Clang -std=c17 with or without -pedantic-errors): the header adapter turns them
    # into the C token they stand for (the spelling is kept for positions).  `typeof` and `asm` are keywords
    # only in GNU mode (-fgnu-keywords).
    "__restrict": ("QUALIFIER", "restrict"), "__restrict__": ("QUALIFIER", "restrict"),
    "__const": ("QUALIFIER", "const"), "__const__": ("QUALIFIER", "const"),
    "__volatile": ("QUALIFIER", "volatile"), "__volatile__": ("QUALIFIER", "volatile"),
    "__inline": ("FUNCTION_SPEC", "inline"), "__inline__": ("FUNCTION_SPEC", "inline"),
    "__auto_type": ("TYPE", "__auto_type"),
    "__typeof__": ("GNU_TYPEOF", "__typeof__"), "__typeof": ("GNU_TYPEOF", "__typeof__"),
    "_Float128": ("TYPE", "_Float128"),
    # GNU __alignof__ takes an expression or a type name, like sizeof: parsed by the sizeof rules
    "__alignof__": ("SIZEOF", "__alignof__"), "__alignof": ("SIZEOF", "__alignof__"),
    "__signed__": ("TYPE", "signed"), "__signed": ("TYPE", "signed"),
    "__complex__": ("TYPE", "_Complex"), "__complex": ("TYPE", "_Complex"),
    "__builtin_va_list": ("TYPE", "__builtin_va_list"),
    # the typedef Clang predeclares (ASTContext::getNSConstantStringType: a struct of the isa pointer, flags, the
    # string and its length), the type of __builtin___NSStringMakeConstantString's result
    "__NSConstantString": ("TYPE", "__NSConstantString"),
    # __int128 is a keyword of Clang (x86_64 and every 64-bit target); __int128_t / __uint128_t are typedef
    # names Clang predeclares (implicit TypedefDecls), taken here as the types they name
    "__int128": ("TYPE", "__int128"),
    "__int128_t": ("TYPE", "__int128_t"), "__uint128_t": ("TYPE", "__uint128_t"),
    # GNU thread-local storage class (Clang: TLS like _Thread_local)
    "__thread": ("STORAGE", "_Thread_local"),
    # GNU local labels and complex parts (the parser checks GNU mode / system header like __extension__)
    "__label__": ("GNU_LABEL", "__label__"),
    "__real__": ("GNU_REAL", "__real__"), "__real": ("GNU_REAL", "__real__"),
    "__imag__": ("GNU_REAL", "__imag__"), "__imag": ("GNU_REAL", "__imag__"),
}


def _target_types():
    """The builtin types Clang predeclares for the target of ``ORION_CLANG_TARGET`` (AArch64: the SVE / SME
    scalable vector types, clang_builtins.AARCH64_TYPES; spec §12.17.1)."""
    from orionparser.languages.c.targets import target_arch
    if target_arch() != "aarch64":
        return {}
    from .clang_builtins import AARCH64_TYPES
    return {name: ("TYPE", name) for name in AARCH64_TYPES}


def _without_int128():
    """A 32-bit ARM target (``ORION_CLANG_TARGET``) has no 128-bit integer: Clang does not predeclare
    __int128_t / __uint128_t there (an unknown type name), and `__int128` is an error at its use."""
    from orionparser.languages.c.targets import target_arch
    return target_arch() == "arm"


_ALIASES.update(_target_types())
if _without_int128():
    del _ALIASES["__int128_t"], _ALIASES["__uint128_t"]
# The typedef names Clang predeclares (implicit TypedefDecls of the translation unit): they are type names where a
# type specifier may stand and ordinary identifiers elsewhere — a declarator after a type specifier, a member, a
# parameter, a tag or a label of that name, a variable that hides them (pipeline.py: a NAME the parser turns into
# TYPE; audit9 T).
SOFT_TYPEDEFS = frozenset(name for name in ("__NSConstantString", "__int128_t", "__uint128_t") if name in _ALIASES)
# The reserved spellings that are keywords in every mode (Clang -std=c17, with or without -pedantic-errors), in
# user code too: the strict parse (gnu_extensions=False) stands for Clang -std=c17 -pedantic-errors (spec §12.1).
# `_Float128` is a type only where GCC's headers use it (Clang has no such keyword on x86_64).
_KEYWORDS = frozenset(set(_ALIASES) - {"_Float128"}) | {"__attribute", "__attribute__", "__asm", "__asm__",
                                                        "__extension__"}
_GROUPED = {"__attribute", "__attribute__", "__asm", "__asm__"}
_ASM = {"__asm", "__asm__"}
# GNU asm qualifiers (`__asm__ volatile goto (…)`): the spellings that may stand between the keyword and its `(`
_ASM_QUALIFIERS = {("QUALIFIER", "volatile"), ("FUNCTION_SPEC", "inline"), ("GOTO", "goto")}
_ASM_QUALIFIER_NAMES = {"__volatile", "__volatile__", "__inline", "__inline__"}


def _c23_attribute_groups(tokens, extensions):
    """`[[ ... ]]` (C23 attributes, which Clang 18 takes in C17 as an extension) as one token ``C23_ATTRIBUTE``:
    ``attributes`` = [{"scope", "name", "offset" (of the name), "args" (None, or (offset of the `(`, tokens))}],
    ``end`` = the offset after the closing `]]`; the parser decides where it may stand (tokens_for_parse).  A `[[`
    that is not closed by `]]` is left as it is."""
    pending = []
    tokens = iter(tokens)
    while True:
        token = pending.pop(0) if pending else next(tokens, None)
        if token is None:
            return
        if token.type != "[":
            yield token
            continue
        second = pending.pop(0) if pending else next(tokens, None)
        if second is None or second.type != "[":
            yield token
            if second is not None:
                pending.insert(0, second)
            continue
        inner, depth, closed = [], 0, None
        while True:
            item = next(tokens, None)
            if item is None:
                break
            if item.type in ("(", "[", "{"):
                depth += 1
            elif item.type in (")", "}"):
                depth -= 1
            elif item.type == "]":
                if depth == 0:
                    after = next(tokens, None)
                    if after is not None and after.type == "]":
                        closed = after
                        break
                    inner.append(item)
                    if after is not None:
                        inner.append(after)
                        if after.type in ("(", "[", "{"):
                            depth += 1
                    if after is None:
                        break
                    continue
                depth -= 1
            inner.append(item)
        if closed is None:                   # (not an attribute list: the parser reports what it is)
            yield token
            yield second
            yield from inner
            continue
        token.type = "C23_ATTRIBUTE"
        token.end = closed.lexpos + 1
        token.attributes = _c23_attribute_list(inner)
        token.c23_record = extensions
        yield token


def _c23_attribute_list(inner):
    """The attributes of `[[ a, gnu::b(1), c ]]` (an empty one between commas is no attribute)."""
    items, current, depth = [], [], 0
    for token in inner + [None]:
        if token is None or (token.type == "," and depth == 0):
            if current:
                items.append(current)
            current = []
            continue
        if token.type in ("(", "[", "{"):
            depth += 1
        elif token.type in (")", "]", "}"):
            depth -= 1
        current.append(token)
    out = []
    for item in items:
        text = lambda t: getattr(t, "spelling", None) or str(t.value)    # noqa: E731
        scope, k = None, 0
        if len(item) >= 4 and item[1].type == ":" and item[2].type == ":":
            scope, k = text(item[0]), 3
        name = item[k] if k < len(item) else item[0]
        args = None
        if k + 1 < len(item) and item[k + 1].type == "(":
            args = (item[k + 1].lexpos, item[k + 2:-1] if item[-1].type == ")" else item[k + 2:])
        out.append({"scope": scope, "name": text(name), "offset": item[0].lexpos, "args": args,
                    "extra": len(item) > k + 1 and args is None})
    return out


def _broken_group(token, spelling, opening=False, end=0):
    """`__attribute__` / `__asm__` without its `(` (``opening``: the token that stands there, None at the end of the
    file) or whose `)` is missing: a token that is an error once the parser comes to it (tokens_for_parse) — what is
    wrong with the token before it comes first (`static x __attribute__((unused) ;`; audit9 Zg)."""
    token.type = "BROKEN_GROUP"
    if opening is False:
        token.lex_error = (token.lexpos, f"unclosed {spelling}")
    elif spelling.startswith("__attribute"):            # (ExpectAndConsume: at the end of the previous token)
        token.lex_error = (token.lexpos + len(spelling), "expected '(' after 'attribute'")
    else:
        token.lex_error = (opening.lexpos if opening is not None else end, "expected '(' after 'asm'")
        token.asm_opening = True
    return token


def _attribute_break(group, source):
    """(the offset where Clang expects a `)` in the attribute group ``group`` — its tokens from the first `(`, never
    closed —, how many `)` close what is read there, the offset of the token that stands there), or None: ParseGNUAttributes reads names, their arguments and
    `,` between them, then `))`, and reports at the end of the token before (`__attribute__((aligned(4)) x;`; spec
    12.22.22)."""
    if len(group) < 2 or group[1].type != "(":
        return None

    def before(i, count):
        start = group[i].lexpos if i < len(group) else len(source)
        end = start
        while True:
            end = len(source[:end].rstrip())
            line = source.rfind("\n", 0, end) + 1
            if not source.startswith("#", line):
                return end, count, start
            end = line                      # (a line marker or a `#pragma` between the two tokens)
    i = 2
    while i < len(group) and re.match(r"[A-Za-z_]", source[group[i].lexpos:group[i].lexpos + 1]) or \
            i < len(group) and group[i].type == ",":
        if group[i].type == ",":
            i += 1
            continue
        i += 1
        if i < len(group) and group[i].type == "(":
            depth = 0
            while i < len(group):
                kind = group[i].type
                if kind in ("(", "["):
                    depth += 1
                elif kind in (")", "]"):
                    depth -= 1
                elif kind in (";", "{", "}"):
                    return None             # (inside the arguments: an expression's error)
                i += 1
                if not depth:
                    break
            else:
                return None
        if i >= len(group) or group[i].type != ",":
            break
    if i < len(group) and group[i].type == ")":
        return before(i + 1, 1)
    return before(i, 2)


def header_tokens(tokens, grammar, extensions):
    tokens = _c23_attribute_groups(tokens, extensions)
    # ``gnu_extensions`` (graph analysis only) applies the same adapter to every token,
    # as GCC/Clang accept these spellings in user code too. The plain C17 parse leaves it off.
    gnu = getattr(grammar, "gnu_extensions", False)
    tolerant = getattr(grammar, "tolerant", False)       # a broken group is noted in ``notes`` instead of raising
    notes = getattr(grammar, "lex_notes", None)
    if notes is None:
        notes = grammar.lex_notes = []
    dropped = None               # the offset of an attribute dropped right before this token
    starts = getattr(grammar, "attribute_starts", None)
    if starts is None:
        starts = grammar.attribute_starts = {}
    for token in tokens:
        attribute_before, dropped = dropped, None
        if attribute_before is not None:
            # (where the attributes right before this token begin: a declaration that starts with them begins
            # there, as Clang's Decl::getBeginLoc - spec §12.3)
            starts[token.lexpos] = attribute_before[0]
        token.system_header = grammar.in_system_header or gnu
        token.in_system = grammar.in_system_header       # (a system header indeed, whatever the mode)
        if getattr(token, "gnu_imaginary", False):
            extensions.append({"spelling": token.value, "offset": token.lexpos})
        # `__asm__` / `__asm` are keywords in every mode (Clang -std=c17 too); `asm` only in GNU mode
        # (Clang with -fgnu-keywords, which GNU mode stands for; spec §12.1.2)
        is_asm = token.type == "NAME" and (token.value in _ASM or (gnu and token.value == "asm"))
        if not is_asm and (token.type != "NAME" or not (token.system_header or token.value in _KEYWORDS)):
            yield token
            continue
        spelling = token.value
        if spelling in SOFT_TYPEDEFS and not is_asm:
            yield token                 # (a NAME: the parser decides, pipeline.py)
            continue
        if gnu and spelling == "typeof":
            token.spelling = spelling           # GNU keyword `typeof` (Clang -fgnu-keywords): `__typeof__`
            token.type, token.value = "GNU_TYPEOF", "__typeof__"
            extensions.append({"spelling": spelling, "offset": token.lexpos})
            yield token
            continue
        if not is_asm and spelling not in _ALIASES and spelling not in _GROUPED and spelling != "__extension__":
            yield token
            continue
        if spelling == "_Float128" and not token.in_system:
            yield token         # (not a keyword of Clang: GCC's name, a type only in the system headers)
            continue
        if spelling == "__extension__":
            # Every mode (a keyword of Clang -std=c17): the parser decides (tokens_for_parse): a unary operator
            # in an expression (Clang's UnaryOperator ``__extension__``), dropped before a declaration.  Outside
            # GNU mode it also silences the pedantic checks of what it covers, as in Clang -pedantic-errors.
            extensions.append({"spelling": spelling, "offset": token.lexpos})
            token.spelling = spelling
            token.type = "GNU_EXTENSION"
            yield token
            continue

        end = token.lexpos + len(spelling)
        resume = None            # tolerant mode: the token that ended a group that was never closed
        qualifiers = []          # asm: the qualifiers between the keyword and its `(`
        group = []               # asm: the tokens from the qualifiers to the closing `)`
        if spelling in _GROUPED or is_asm:
            opening = next(tokens, None)
            while is_asm and opening is not None and (
                    (opening.type, opening.value) in _ASM_QUALIFIERS
                    or (opening.type == "NAME" and opening.value in _ASM_QUALIFIER_NAMES)):
                if opening.type == "NAME":      # `__volatile__` & co.: the qualifier, whatever the mode
                    opening.spelling = opening.value
                    opening.type, opening.value = _ALIASES[opening.value]
                qualifiers.append(opening)
                opening = next(tokens, None)
            if opening is None or opening.type != "(":
                if not tolerant:
                    yield _broken_group(token, spelling, opening, len(grammar.source))
                    return
                notes.append((token.lexpos, f"expected ( after {spelling}"))
                yield from header_tokens(iter(qualifiers), grammar, extensions)
                if opening is not None:
                    yield opening                 # the word is dropped, what follows is read as it is
                continue
            depth = 1
            group = qualifiers + [opening]
            for item in tokens:
                if tolerant and item.type in (";", "{", "}"):
                    # an attribute does not hold a `;` or a brace: the group is taken to end before it
                    notes.append((token.lexpos, f"unclosed {spelling}"))
                    resume = item
                    group = None
                    break
                group.append(item)
                if item.type == "(":
                    depth += 1
                elif item.type == ")":
                    depth -= 1
                    if not depth:
                        end = item.lexpos + 1
                        break
            else:
                if not tolerant:
                    if not is_asm:
                        token.missing_close = _attribute_break(group, grammar.source)
                    else:               # (as a statement it is parsed up to the error; spec 12.22.22)
                        token.asm_qualifiers = qualifiers
                        token.asm_group = list(header_tokens(iter(group), grammar, extensions))
                        token.asm_record = (extensions, {"spelling": spelling, "offset": token.lexpos})
                        token.after_attribute = attribute_before
                    yield _broken_group(token, spelling)
                    return
                notes.append((token.lexpos, f"unclosed {spelling}"))
                group = None
        if not is_asm and not tolerant and not token.in_system and len(group) > 1 and group[1].type != "(":
            token = _broken_group(token, spelling)      # (`__attribute__(unused)`)
            token.lex_error = (group[1].lexpos, "expected '(' after '('")
            yield token
            return
        record = {"spelling": grammar.source[token.lexpos:end], "offset": token.lexpos}
        if is_asm and group:
            # The parser decides (tokens_for_parse): where a statement or an external declaration may start it
            # is a GNU asm statement / file-scope asm and the group is parsed; right after the declarator of a
            # declaration it is an asm label (`int f(void) __asm__("f_real");`), dropped as before; anywhere
            # else it is an error.
            token.type = "GNU_ASM"
            token.asm_qualifiers = qualifiers
            token.asm_group = list(header_tokens(iter(group), grammar, extensions))
            token.asm_record = (extensions, record)
            token.after_attribute = attribute_before
            yield token
            continue
        if is_asm:                  # tolerant mode: a broken group, dropped
            extensions.append(record)
            if resume is not None:
                yield resume
            continue
        extensions.append(record)
        if spelling in _GROUPED:
            # (a run of attributes: from the first)
            dropped = (attribute_before[0] if attribute_before is not None else token.lexpos, end)
        if spelling in _ALIASES:
            token.spelling = spelling  # keeps the source extent for position tables
            token.type, token.value = _ALIASES[spelling]
            yield token
        if resume is not None:
            yield resume
    if dropped is not None:             # (attributes at the end of the file: `int x __attribute__((unused))`)
        starts[len(grammar.source)] = dropped[0]
