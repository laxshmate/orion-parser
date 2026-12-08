"""Recognize implementation-reserved syntax emitted by GNU system headers."""
# Only tokens under a preprocessor line marker with flag 3 enter this adapter.
_ALIASES = {
    "__restrict": ("QUALIFIER", "restrict"), "__restrict__": ("QUALIFIER", "restrict"),
    "__const": ("QUALIFIER", "const"), "__const__": ("QUALIFIER", "const"),
    "__volatile": ("QUALIFIER", "volatile"), "__volatile__": ("QUALIFIER", "volatile"),
    "__inline": ("FUNCTION_SPEC", "inline"), "__inline__": ("FUNCTION_SPEC", "inline"),
    "__auto_type": ("TYPE", "__auto_type"), "__typeof__": ("GNU_TYPEOF", "__typeof__"),
    "_Float128": ("TYPE", "_Float128"),
    # GNU __alignof__ takes an expression or a type name, like sizeof: parsed by the sizeof rules
    "__alignof__": ("SIZEOF", "__alignof__"), "__alignof": ("SIZEOF", "__alignof__"),
    "__signed__": ("TYPE", "signed"), "__builtin_va_list": ("TYPE", "__builtin_va_list"),
}
_GROUPED = {"__attribute", "__attribute__", "__asm", "__asm__"}


def header_tokens(tokens, grammar, extensions):
    # ``gnu_extensions`` (graph analysis only) applies the same adapter to every token,
    # as GCC/Clang accept these spellings in user code too. The plain C17 parse leaves it off.
    gnu = getattr(grammar, "gnu_extensions", False)
    tolerant = getattr(grammar, "tolerant", False)       # a broken group is noted in ``notes`` instead of raising
    notes = getattr(grammar, "lex_notes", None)
    if notes is None:
        notes = grammar.lex_notes = []
    for token in tokens:
        token.system_header = grammar.in_system_header or gnu
        if getattr(token, "gnu_imaginary", False):
            extensions.append({"spelling": token.value, "offset": token.lexpos})
        if not token.system_header or token.type != "NAME":
            yield token
            continue
        spelling = token.value
        if spelling not in _ALIASES and spelling not in _GROUPED and spelling != "__extension__":
            yield token
            continue
        if spelling == "__extension__" and gnu:
            # GNU mode: the parser decides (tokens_for_parse): a unary operator in an expression
            # (Clang's UnaryOperator ``__extension__``), dropped before a declaration.
            extensions.append({"spelling": spelling, "offset": token.lexpos})
            token.spelling = spelling
            token.type = "GNU_EXTENSION"
            yield token
            continue

        end = token.lexpos + len(spelling)
        resume = None            # tolerant mode: the token that ended a group that was never closed
        if spelling in _GROUPED:
            opening = next(tokens, None)
            if opening is None or opening.type != "(":
                if not tolerant:
                    raise grammar.error(token.lexpos, f"expected ( after {spelling}")
                notes.append((token.lexpos, f"expected ( after {spelling}"))
                if opening is not None:
                    yield opening                 # the word is dropped, what follows is read as it is
                continue
            depth = 1
            for item in tokens:
                if tolerant and item.type in (";", "{", "}"):
                    # an attribute does not hold a `;` or a brace: the group is taken to end before it
                    notes.append((token.lexpos, f"unclosed {spelling}"))
                    resume = item
                    break
                if item.type == "(":
                    depth += 1
                elif item.type == ")":
                    depth -= 1
                    if not depth:
                        end = item.lexpos + 1
                        break
            else:
                if not tolerant:
                    raise grammar.error(token.lexpos, f"unclosed {spelling}")
                notes.append((token.lexpos, f"unclosed {spelling}"))
        extensions.append({"spelling": grammar.source[token.lexpos:end], "offset": token.lexpos})
        if spelling in _ALIASES:
            token.spelling = spelling  # keeps the source extent for position tables
            token.type, token.value = _ALIASES[spelling]
            yield token
        if resume is not None:
            yield resume
