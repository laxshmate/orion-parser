"""The tokens of TypeScript 5.9.3 as its parser asks for them, with the scanner's diagnostics.

``Scanner`` is the base of ``reader.Reader``.  A token is described by the attributes of the reader:

* ``tok``: its kind.  Punctuation and keywords stand for themselves; the other kinds are written in angle brackets.
* ``full``, ``start``, ``end``: where its leading trivia, its text and what follows it start.
* ``value``: the name or the cooked text.
* ``bits``: ``NEW_LINE`` (a line break before it), ``ESCAPED``, ``BRACED_ESCAPE``, ``BAD_ESCAPE`` and ``STAR``.

What a scan from an offset gives does not depend on anything else, so it is kept (``seen``): the parser looks ahead often.
"""
import re

RESERVED = tuple("""
break case catch class const continue debugger default delete do else enum export extends false finally for function if import in
instanceof new null return super switch this throw true try typeof var void while with
""".split())
CONTEXTUAL = tuple("""
implements interface let package private protected public static yield abstract accessor as asserts assert any async await boolean
constructor declare get infer intrinsic is keyof module namespace never out readonly require number object satisfies set string
symbol type undefined unique unknown using from global bigint override of defer
""".split())
KEYWORDS = {word: word for word in RESERVED + CONTEXTUAL}

NAME, PRIVATE, STRING, NUMBER, BIGINT, REGEXP = "<name>", "<private>", "<string>", "<number>", "<bigint>", "<regexp>"
TEMPLATE, HEAD, MIDDLE, TAIL = "<template>", "<template head>", "<template middle>", "<template tail>"
END, UNKNOWN, JSX_TEXT, MARKER = "<end>", "<unknown>", "<text>", "<conflict marker>"

NEW_LINE, ESCAPED, BRACED_ESCAPE, BAD_ESCAPE, STAR = 1, 2, 4, 8, 16

_BLANK = " \t\v\f\xa0\x85\u1680\u2000-\u200b\u202f\u205f\u3000\ufeff"
_BREAK = "\n\r\u2028\u2029"
_TRIVIA = rf"(?:[{_BLANK}{_BREAK}]++|//[^{_BREAK}]*+|/\*[\s\S]*?\*/)*+"
_LONGER = r"(?![\w$\\\x80-\U0010ffff])"
_PUNCTUATION = (r"=>|={1,3}|!={0,2}|&&=?|&=?|\|\|=?|\|=?|\*\*?=?|\+[+=]?|-[-=]?|\.\.\.|\.(?![0-9])|/(?!\*)=?|<<=?|JSX<=?|>"
                r"|\?\?=?|\?\.(?![0-9])|\?|\^=?|%=?|[(){}\[\];:,~@]")
_FAST = {
    jsx: re.compile(rf"({_TRIVIA})(?:([A-Za-z_$][\w$]*+(?![\\\x80-\U0010ffff]))|({_PUNCTUATION.replace('JSX', closing)})|("
                    rf"\"[^\"\\\n\r]*+\"|'[^'\\\n\r]*+')|((?:(?:0(?![0-9])|[1-9][0-9]*+)(?:\.[0-9]*+)?+|\.[0-9]++)(?:[eE][+-]?[0-9]++)?+{_LONGER}))", re.A)
    for jsx, closing in ((False, ""), (True, r"</(?!\*)|"))}
_SKIPPED = re.compile(_TRIVIA)
_LINE_BREAK = re.compile(f"[{_BREAK}]")
_NOT_BREAK = re.compile(f"[^{_BREAK}]*")
_WORD = re.compile(r"[\w$]+", re.A)
_TEMPLATE_TEXT = re.compile(r"[^`\\$]*")
_STRING_TEXT = {quote: re.compile(rf"[^{quote}\\\n\r]*") for quote in "'\""}
_JSX_TEXT = re.compile("[^{<>}]*")
_NUMBER_PART = re.compile("[0-9_]*")
_HEX = "0123456789abcdefABCDEF"
_BASES = {"x": ("0-9a-fA-F", 1125), "b": ("01", 1177), "o": ("0-7", 1178)}
_SIMPLE_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", "\n": "", "\u2028": "", "\u2029": "", "\r": ""}
_MARKER_LENGTH = 7
_NAME_ESCAPE = re.compile(r"\\u(?:\{([0-9a-fA-F]+)\}?|([0-9a-fA-F]{4}))")


def name_with_escapes(text):
    """What the compiler takes for the name: between two escapes it forgets the text when the second one has braces."""
    first = _NAME_ESCAPE.search(text)
    if first is None:
        return text
    name, position = text[:first.start()], first.start()
    for escape in _NAME_ESCAPE.finditer(text):
        between = "" if escape[1] else text[position:escape.start()]
        name += between + chr(int(escape[1] or escape[2], 16))
        position = escape.end()
    return name + text[position:]


class Scanner:
    def __init__(self, text, *, jsx=False, identifier_char, newest_identifier_char):
        self.text, self.size, self.jsx = text, len(text), jsx
        self.identifier_char, self.newest_identifier_char = identifier_char, newest_identifier_char
        self.fast = _FAST[jsx].match
        self.markers = any(char * _MARKER_LENGTH in text for char in "<=>|")
        self.stars = 0           # whether the asterisks that start the lines of a comment are skipped
        self.seen = {}
        self.errors = []         # (code, start, length, what is meant)
        self.reported = []       # the same with those at the place of the one before a remembered reading, see Reader.once
        self.fresh = False       # whether such a reading has just begun
        self.found = []          # the errors of the token that is being scanned
        self.reset_to(0)

    def reset_to(self, offset):
        self.tok, self.full, self.start, self.end, self.value, self.bits = UNKNOWN, offset, offset, offset, "", 0

    # --- diagnostics --------------------------------------------------------------------------------------------

    def report(self, code, start, length, argument=None):
        errors, reported = self.errors, self.reported
        if not errors or errors[-1][1] != start:    # one diagnostic at a place
            errors.append((code, start, length, argument))
        if self.fresh or not reported or reported[-1][1] != start:
            reported.append((code, start, length, argument))
            self.fresh = False

    def report_found(self, found):
        for error in found:
            self.report(*error)

    # --- trivia ---------------------------------------------------------------------------------------------------

    def after_trivia(self, offset):
        """Where the text starts behind the blanks and comments from an offset on."""
        text = self.text
        if not offset and text.startswith("#!"):
            offset = _NOT_BREAK.match(text).end()
        while True:
            offset = _SKIPPED.match(text, offset).end()
            if text.startswith("/*", offset):
                return self.size
            if not self.markers or not self.at_marker(offset):
                return offset
            offset = self.after_marker(offset)

    def at_marker(self, offset):
        """Whether the marker of a merge conflict starts a line here."""
        text = self.text
        char = text[offset:offset + 1]
        if char not in {"<", "=", ">", "|"} or offset and text[offset - 1] not in _BREAK or offset + _MARKER_LENGTH >= self.size:
            return False
        return text.startswith(char * _MARKER_LENGTH, offset) and (char == "=" or text[offset + _MARKER_LENGTH] == " ")

    def after_marker(self, offset):
        text = self.text
        char = text[offset]
        if char in "<>":
            return _NOT_BREAK.match(text, offset).end()
        while offset < self.size and not (text[offset] in "=>" and text[offset] != char and self.at_marker(offset)):
            offset += 1
        return offset

    # --- the next token -------------------------------------------------------------------------------------------

    def next(self):
        """Scan the next token, after the check of the one that ends here."""
        if self.bits & 6 and self.tok in KEYWORDS:
            self.report(1260, self.start, self.end - self.start)
        return self.scan()

    def scan(self):
        offset = self.end
        known = self.seen.get(offset)
        if known is None or self.stars:
            known = self.scan_at(offset)
        self.tok, self.start, self.end, self.value, self.bits, found = known
        self.full = offset
        if found:
            self.report_found(found)
        return self.tok

    def scan_at(self, offset):
        if not self.markers and not self.stars and offset:
            match = self.fast(self.text, offset)
            if match is not None:
                which = match.lastindex
                start = match.end(1)
                value = match[which]
                bits = NEW_LINE if start != offset and _LINE_BREAK.search(self.text, offset, start) else 0
                if which == 2:
                    kind = KEYWORDS.get(value, NAME)
                elif which == 3:
                    kind = value
                elif which == 4:
                    kind, value = STRING, value[1:-1]
                else:
                    kind = NUMBER
                if which != 5 or value[0] != "." or self.text[start - 1] != "_":    # that "_" is an error of the number
                    known = self.seen[offset] = kind, start, match.end(), value, bits, None
                    return known
        self.found = []
        self.bits = 0
        # An octal number is reported together with a minus sign before it.
        before = self.tok
        kind = self.scan_slowly(offset, before == "-")
        known = kind, self.start, self.end, self.value, self.bits, self.found or None
        if not self.stars and not any(error[0] == 1121 for error in self.found):
            self.seen[offset] = known
        return known

    def scan_slowly(self, offset, minus):
        """The same without the short cut.  It sets ``start``, ``end``, ``value``, ``bits`` and ``found``."""
        text, size, found = self.text, self.size, self.found
        if not offset and text.startswith("#!"):
            offset = _NOT_BREAK.match(text).end()
        while True:
            start = _SKIPPED.match(text, offset).end()
            if _LINE_BREAK.search(text, offset, start):
                self.bits |= NEW_LINE
            if text.startswith("/*", start):
                if _LINE_BREAK.search(text, start):
                    self.bits |= NEW_LINE
                found.append((1010, size, 0, None))
                start = size
            if self.markers and self.at_marker(start):
                found.append((1185, start, _MARKER_LENGTH, None))
                offset = self.after_marker(start)
                continue
            if self.stars and text.startswith("*", start) and text[start + 1:start + 2] not in {"=", "*"} and self.bits & (NEW_LINE | STAR) == NEW_LINE:
                self.bits |= STAR
                offset = start + 1
                continue
            break
        self.start, self.value = start, ""
        if start >= size:
            self.end = size
            return END
        match = self.fast(text, start)
        if match is not None and (match.lastindex != 5 or match[5][0] != "."):
            which, self.value, self.end = match.lastindex, match[match.lastindex], match.end()
            if which == 4:
                self.value = self.value[1:-1]
            return KEYWORDS.get(self.value, NAME) if which == 2 else self.value if which == 3 else STRING if which == 4 else NUMBER
        char = text[start]
        if char in "'\"":
            self.end = start
            self.scan_string()
            return STRING
        if char == "`":
            self.end = start
            return self.scan_template(False)
        if char in "0123456789.":
            return self.scan_number(start, minus)
        if char == "\\":
            self.end = start
            first = self.escaped_identifier_start()
            if first is not None:
                self.value = first + self.identifier_rest()
                return KEYWORDS.get(self.value, NAME)
        elif char == "#":
            return self.scan_private(start)
        elif char == "\ufffd":
            found.append((1490, 0, 0, None))
            self.end = size
            return "<binary>"
        else:
            self.end = start
            if self.identifier_char(char, True):
                self.value = self.plain_identifier()
                return KEYWORDS.get(self.value, NAME)
        found.append((1127, start, 0 if char == "\\" else 1, None))
        self.end = start + 1
        return UNKNOWN

    def scan_private(self, start):
        text = self.text
        self.value, self.end = "#", start + 1
        following = text[start + 1:start + 2]
        if following == "!" and start:
            self.found.append((18026, start, 2, None))
            return UNKNOWN
        first = None
        if following == "\\":
            first = self.escaped_identifier_start()
        elif following and self.identifier_char(following, True):
            first = ""
        if first is None:
            self.found.append((1127, start, 1, None))
        else:
            self.value = "#" + (first + self.identifier_rest() if first else self.plain_identifier())
        return PRIVATE

    # --- identifiers -----------------------------------------------------------------------------------------------

    def peek_escape(self, offset):
        """The character of the escape at an offset, its end and its bit; None when it is none."""
        text = self.text
        if text.startswith("\\u{", offset):
            end = offset + 3
            while end < self.size and text[end] in _HEX:
                end += 1
            if end > offset + 3:
                return int(text[offset + 3:end], 16), end, BRACED_ESCAPE
        elif text.startswith("\\u", offset):
            digits = text[offset + 2:offset + 6]
            if len(digits) == 4 and all(digit in _HEX for digit in digits):
                return int(digits, 16), offset + 6, ESCAPED
        return None

    def read_escape(self, first):
        """The cooked character of an escape in an identifier at the current end, or None."""
        escape = self.peek_escape(self.end)
        if escape is None:
            return None
        code, end, bit = escape
        if code > 0x10ffff or not self.identifier_char(chr(code), first):
            return None
        if bit == BRACED_ESCAPE:
            if self.text[end:end + 1] != "}":
                self.found.append((1199 if end < self.size else 1126, end, 0, None))
                raw = self.text[self.end:end]
                self.end = end
                self.bits |= BAD_ESCAPE
                return raw
            end += 1
        self.bits |= bit
        self.end = end
        return chr(code)

    def escaped_identifier_start(self):
        return self.read_escape(True)

    def plain_identifier(self):
        """An identifier from the current end on that does not start with an escape."""
        text, start = self.text, self.end
        while self.end < self.size:
            match = _WORD.match(text, self.end)
            if match is not None:
                self.end = match.end()
            elif not text[self.end].isascii() and self.identifier_char(text[self.end], False):
                self.end += 1
            else:
                break
        name = text[start:self.end]
        return name + self.identifier_rest() if text.startswith("\\", self.end) else name

    def identifier_rest(self):
        """The rest of an identifier from the current end on."""
        text, result, start = self.text, "", self.end
        while self.end < self.size:
            match = _WORD.match(text, self.end)
            if match is not None:
                self.end = match.end()
                continue
            char = text[self.end]
            if char == "\\":
                at = self.end
                part = self.read_escape(False)
                if part is None:
                    break
                # The compiler forgets what stands between two escapes when the second one has braces.
                result += part if text.startswith("\\u{", at) else text[start:at] + part
                start = self.end
            elif not char.isascii() and self.identifier_char(char, False):
                self.end += 1
            else:
                break
        return result + text[start:self.end]

    def rescan_invalid_identifier(self):
        """Read a character that only newer versions of the language allow in a name as one."""
        offset = self.full
        char = self.text[offset:offset + 1]
        if not char or not self.newest_identifier_char(char, True):
            return False
        kept, self.identifier_char, self.found = self.identifier_char, self.newest_identifier_char, []
        self.start, self.end, self.bits = offset, offset, 0
        self.value = self.plain_identifier()
        self.identifier_char = kept
        self.tok = KEYWORDS.get(self.value, NAME)
        self.report_found(self.found)
        return self.tok == NAME

    # --- numbers --------------------------------------------------------------------------------------------------

    def separated(self, offset, digits=None):
        """The end and the digits of a part of a number, with the errors of its separators."""
        text, found = self.text, self.found
        part = (_NUMBER_PART if digits is None else re.compile(f"[{digits}_]*")).match(text, offset)
        allowed = previous = False
        if "_" in part[0]:
            for index, char in enumerate(part[0], offset):
                if char != "_":
                    allowed, previous = True, False
                elif allowed:
                    allowed, previous = False, True
                else:
                    found.append((6189 if previous else 6188, index, 1, None))
        if part.end() and text[part.end() - 1] == "_":
            found.append((6188, part.end() - 1, 1, None))
        return part.end(), part[0].replace("_", "")

    def scan_number(self, start, minus):
        text, found = self.text, self.found
        base = text[start + 1:start + 2].lower()
        if text[start] == "0" and base in _BASES and start + 2 < self.size:
            digits, code = _BASES[base]
            self.end, value = self.separated(start + 2, digits)
            if not value:
                found.append((code, self.end, 0, None))
            if text.startswith("n", self.end):
                self.end += 1
                return BIGINT
            return NUMBER
        leading_zero = False
        end = start
        if text[start] == "0" and text.startswith("_", start + 1):
            found.append((6188, start + 1, 1, None))
            end, _ = self.separated(start)
        elif text[start] == "0" and text[start + 1:start + 2].isdigit() and text[start + 1:start + 2].isascii():
            end = re.compile("[0-9]*").match(text, start).end()
            if re.fullmatch("[0-7]+", text[start:end]):
                start -= minus
                self.end = end
                found.append((1121, start, end - start, None))
                return NUMBER
            leading_zero = True
        else:
            end, _ = self.separated(start)
        fraction = text.startswith(".", end)
        if fraction:
            end, _ = self.separated(end + 1)
        self.end, scientific = end, False
        if text[end:end + 1] in {"e", "E"}:
            scientific = True
            at = end + 1 + (text[end + 1:end + 2] in {"+", "-"})
            self.end, digits = self.separated(at)
            if digits:
                end = self.end
            else:
                found.append((1124, self.end, 0, None))
        if leading_zero:
            found.append((1489, start, end - start, None))
            return NUMBER
        if fraction or scientific:
            self.check_after_number(start, scientific and not fraction)
            return NUMBER
        kind = NUMBER
        if text.startswith("n", self.end):
            self.end += 1
            kind = BIGINT
        self.check_after_number(start, False)
        return kind

    def check_after_number(self, start, scientific):
        at = self.end
        char = self.text[at:at + 1]
        if not char or not self.identifier_char(char, True):
            return
        name = self.identifier_rest()
        units = len(name.encode("utf-16-le", "surrogatepass")) // 2    # what is left of a name with escapes, see there
        if units == 1 and char == "n":
            self.found.append((1352 if scientific else 1353, start, at - start + 1, None))
        else:
            covered = self.text[at:self.end].encode("utf-16-le", "surrogatepass")[:2 * units]
            self.found.append((1351, at, len(covered.decode("utf-16-le", "surrogatepass")), None))
            self.end = at

    # --- strings and templates ------------------------------------------------------------------------------------

    def scan_string(self, attribute=False):
        text, parts = self.text, []
        quote = text[self.end]
        self.end += 1
        while True:
            if attribute:
                end = text.find(quote, self.end)
                end = self.size if end < 0 else end
            else:
                end = _STRING_TEXT[quote].match(text, self.end).end()
            parts.append(text[self.end:end])
            self.end = end
            if end < self.size and text[end] == "\\":
                parts.append(self.scan_escape(True))
                continue
            if end < self.size and text[end] == quote:
                self.end += 1
            else:
                self.found.append((1002, end, 0, None))
            break
        self.value = "".join(parts)

    def scan_template(self, reports):
        """A template or its part from the current end on; ``reports`` tells whether a wrong escape is an error."""
        text, parts = self.text, []
        opened = text[self.end] == "`"
        self.end += 1
        while True:
            end = _TEMPLATE_TEXT.match(text, self.end).end()
            parts.append(text[self.end:end])
            self.end = end
            if end >= self.size:
                self.found.append((1160, end, 0, None))
                kind = TEMPLATE if opened else TAIL
                break
            if text[end] == "`":
                self.end += 1
                kind = TEMPLATE if opened else TAIL
                break
            if text.startswith("${", end):
                self.end += 2
                kind = HEAD if opened else MIDDLE
                break
            if text[end] == "\\":
                parts.append(self.scan_escape(reports))
            else:
                parts.append("$")
                self.end += 1
        self.value = "".join(parts)
        return kind

    def scan_escape(self, reports):
        text, size, start = self.text, self.size, self.end
        self.end += 2
        if start + 1 >= size:
            self.end = start + 1
            self.found.append((1126, self.end, 0, None))
            return ""
        char = text[start + 1]
        following = text[self.end:self.end + 1]
        if char in "01234567" and not (char == "0" and following not in set("0123456789")):
            for _ in range(2 if char in "0123" else 1):
                if text[self.end:self.end + 1] in set("01234567"):
                    self.end += 1
            self.bits |= BAD_ESCAPE
            if reports:
                self.found.append((1487, start, self.end - start, None))
            return chr(int(text[start + 1:self.end], 8))
        if char in "89":
            self.bits |= BAD_ESCAPE
            if reports:
                self.found.append((1488, start, self.end - start, None))
            return char
        if char == "0":
            return "\0"
        if char == "u" and following == "{":
            return self.braced_escape(start, reports)
        if char in "ux":
            stop = start + (6 if char == "u" else 4)
            while self.end < stop:
                if self.end >= size or text[self.end] not in _HEX:
                    self.bits |= BAD_ESCAPE
                    if reports:
                        self.found.append((1125, self.end, 0, None))
                    return text[start:self.end]
                self.end += 1
            if char == "u":
                self.bits |= ESCAPED
            return chr(int(text[start + 2:stop], 16))
        if char == "\r" and following == "\n":
            self.end += 1
        return _SIMPLE_ESCAPES.get(char, char)

    def braced_escape(self, start, reports):
        text = self.text
        end = start + 3
        while end < self.size and text[end] in _HEX:
            end += 1
        errors, digits = [], text[start + 3:end]
        if not digits:
            errors.append((1125, end, 0, None))
        elif int(digits, 16) > 0x10ffff:
            errors.append((1198, start + 3, end - start - 3, None))
        if end >= self.size:
            errors.append((1126, end, 0, None))
        elif text[end] == "}":
            end += 1
        else:
            errors.append((1199, end, 0, None))
        self.end = end
        if errors:
            self.bits |= BAD_ESCAPE
            if reports:
                self.found.extend(errors)
            return text[start:end]
        self.bits |= BRACED_ESCAPE
        return chr(int(digits, 16))

    # --- tokens that are scanned again ---------------------------------------------------------------------------------

    def rescan_greater(self):
        """Join a ">" with what follows it, where an operator can stand."""
        if self.tok == ">":
            text, end = self.text, self.end
            following = text[end:end + 3]
            if following[:1] == ">" or following[:1] == "=":
                more = (">>=" if following == ">>=" else ">>" if following[:2] == ">>" else ">=" if following[:2] == ">=" else ">"
                        ) if following[0] == ">" else "="
                self.tok = ">" + more
                self.end += len(more)
        return self.tok

    def rescan_less(self):
        if self.tok == "<<":
            self.tok, self.end = "<", self.start + 1
        return self.tok

    def rescan_slash(self):
        """Read the regular expression that starts with the current slash."""
        text, start = self.text, self.start
        position, in_class = start + 1, False
        pattern = _REGEXP_STEP
        while True:
            position = pattern[in_class].match(text, position).end()
            char = text[position:position + 1]
            if not char or char in _BREAK:
                self.end = self.end_of_unterminated(start + 1, position)
                self.report(1161, start, self.end - start)
                break
            if char == "/":
                self.end = position + 1
                bits = self.bits
                while self.end < self.size and (_WORD.match(text, self.end) or not text[self.end].isascii() and self.identifier_char(text[self.end], False)):
                    match = _WORD.match(text, self.end)
                    self.end = match.end() if match else self.end + 1
                self.bits = bits
                break
            in_class = char == "["
            position += 1
        self.tok = REGEXP

    def end_of_unterminated(self, position, stop):
        """Where the compiler lets a regular expression end that has no slash at its end: before a bracket that it does not open."""
        text = self.text
        escaped = quantifier = False
        classes = groups = 0
        while position < stop:
            char = text[position]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == "[":
                classes += 1
            elif char == "]" and classes:
                classes -= 1
            elif not classes:
                if char == "{":
                    quantifier = True
                elif char == "}" and quantifier:
                    quantifier = False
                elif not quantifier:
                    if char == "(":
                        groups += 1
                    elif char == ")" and groups:
                        groups -= 1
                    elif char in ")]}":
                        break
            position += 1
        while text[position - 1] == ";" or _SPACE.match(text, position - 1):
            position -= 1
        return position

    def rescan_template(self, tagged):
        self.end, self.found = self.start, []
        self.tok = self.scan_template(not tagged)
        self.report_found(self.found)
        return self.tok

    # --- JSX ------------------------------------------------------------------------------------------------------

    def scan_jsx(self):
        """The next token between two tags."""
        text = self.text
        self.full = self.start = start = self.end
        if start >= self.size:
            self.tok = END
        elif text[start] == "<" and text.startswith("</", start):
            self.tok, self.end = "</", start + 2
        elif text[start] in "<{":
            self.tok, self.end = text[start], start + 1
        else:
            position = start
            while True:
                position = _JSX_TEXT.match(text, position).end()
                char = text[position:position + 1]
                if not char or char == "{":
                    break
                if char == "<":
                    if self.markers and self.at_marker(position):
                        self.report(1185, position, _MARKER_LENGTH)
                        self.end = self.after_marker(position)
                        self.tok = MARKER
                        return self.tok
                    break
                self.report(1382 if char == ">" else 1381, position, 1)
                position += 1
            self.tok, self.end, self.value = JSX_TEXT, position, text[start:position]
        return self.tok

    def rescan_jsx(self):
        self.end = self.full
        return self.scan_jsx()

    def scan_jsx_name(self):
        """Extend a name by what only the names of tags and attributes hold."""
        if self.tok == NAME or self.tok == PRIVATE or self.tok in KEYWORDS:
            self.found = []
            while self.end < self.size:
                if self.text[self.end] == "-":
                    self.value += "-"
                    self.end += 1
                    continue
                at = self.end
                self.value += self.identifier_rest()
                if self.end == at:
                    break
            self.report_found(self.found)
            self.tok = KEYWORDS.get(self.value, NAME)
        return self.tok

    def scan_jsx_value(self):
        if self.text[self.end:self.end + 1] in {"'", '"'}:
            # The start of the token stays where it was.
            self.full, self.found = self.end, []
            self.scan_string(attribute=True)
            self.report_found(self.found)
            self.tok = STRING
            return self.tok
        return self.scan()


_REGEXP_STEP = {False: re.compile(rf"(?:[^/\\\[{_BREAK}]++|\\[^{_BREAK}])*+\\?"), True: re.compile(rf"(?:[^\]\\{_BREAK}]++|\\[^{_BREAK}])*+\\?")}
_SPACE = re.compile(f"[{_BLANK}{_BREAK}]")
