"""Stage 4: Merge backslash-continued lines.

Follows the same pattern as the C reference preprocessor:
buffer lines ending with `\\`, then join with the next line.
"""


def merge_backslash_lines(source: str) -> tuple[str, list[str]]:
    """Merge lines ending with backslash into a single logical line."""
    lines = source.splitlines()
    merged: list[str] = []
    logs: list[str] = []

    buffer = ""
    merge_start: int | None = None

    in_triple = None
    for i, line in enumerate(lines):
        line_no = i + 1
        stripped = line.rstrip()
        comment, in_triple = comment_start(line, in_triple)

        if stripped.endswith("\\") and comment is None:
            if merge_start is None:
                merge_start = line_no
            buffer = buffer + stripped[:-1]
        else:
            if merge_start is not None:
                buffer = buffer + line
                merged = merged + [buffer]
                logs = logs + [
                    f"[Preprocessing: MergeBackslashLines] "
                    f"Lines {merge_start}-{line_no}: Merged continuation"
                ]
                buffer = ""
                merge_start = None
            else:
                merged = merged + [line]

    # Unterminated continuation at EOF
    if merge_start is not None:
        merged = merged + [buffer]
        logs = logs + [
            f"[Preprocessing: MergeBackslashLines] "
            f"Line {merge_start}: Unterminated continuation at EOF"
        ]

    return "\n".join(merged) + "\n" if merged else "", logs


def comment_start(line: str, in_triple: str | None) -> tuple[int | None, str | None]:
    """Column of a ``#`` comment on ``line`` (outside strings), and the open triple quote after it.

    A backslash at the end of a comment (``# ^\``) is not a line continuation.
    """
    i = 0
    n = len(line)
    quote = in_triple
    while i < n:
        c = line[i]
        if quote is not None:
            if c == "\\":
                i += 2
                continue
            if line.startswith(quote, i):
                i += len(quote)
                quote = None
                continue
            i += 1
            continue
        if c == "#":
            return i, None
        if c in "'\"":
            triple = line[i:i + 3]
            quote = triple if triple in ("'''", '\"\"\"') else c
            i += len(quote)
            continue
        i += 1
    if quote is not None and len(quote) == 1:
        quote = None   # an unterminated one-line string ends with the line (or continues with "\\")
    return None, quote
