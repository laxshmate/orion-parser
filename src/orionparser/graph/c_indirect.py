"""Candidate callees of function-pointer calls (docs/specs/c-property-graph-spec.md §6.4).

    resolve_indirect(g)      # g: a C graph with the value-flow facts of graph.c_flow in g.graph["fp_ir"]

The facts say where values move (assignments, initializers, arguments, returns, calls).  They are solved as
*sets*, without the order of statements: the containers that can hold a function's address (variables,
parameters, returns, struct members per struct type and member name, arrays as a whole) get the functions
that flow into them; a pointer to a container (``&p``, an array that decays) is a value too, so ``*pp = f``
works; an indirect call's callee set is the functions in its callee expression's value, and binds the
call's arguments to the parameters of every candidate (so the facts of one function reach another, and, in a
project, another translation unit).

An indirect call is **complete** when its callee expression's value is closed: every value that can flow into
it was seen.  It is not (``complete=False``, with reasons) when a value of unknown origin can reach it: an
integer cast to a pointer, an unanalyzed external function's return or the memory such a function was
given, a parameter of a function that outside code calls (a function whose address was handed to an
external function; every exported function when the analyzed code has no ``main``), a variable defined
outside, ``va_arg``.  For such a call the functions of a compatible type whose address is taken anywhere are
kept as ``Call.indirect["fallback"]``.

The result goes into the call layer: ``Call → Func`` edges ``certainty=candidate, resolution=indirect,
complete, via, evidence`` (``via``: the variables the callee expression reads, as before; ``evidence``: where
the function's address was written, ``file:line,…``), ``Call.indirect`` (``complete``, ``reasons``,
``candidates``, ``fallback``), and a summary in ``g.graph["indirect"]``.  A call with no candidate gets the
Unresolved callee edge the builder always had.  Direct calls are not touched.
"""
from __future__ import annotations

from collections import defaultdict, deque
import re

from . import model as M

TOP = ("T",)          # memory the analysis cannot tell apart (heap, what an unknown pointer points to)
ESC = ("esc",)        # values handed to external code (functions here may be called from outside)
XESC = ("xesc",)      # ... and memory it may write

# External (not analyzed) functions that neither write function pointers through their arguments nor return
# one: their arguments are not "exposed" (callbacks passed to them still escape).
_NO_EXPOSE = frozenset("""
printf fprintf sprintf snprintf vprintf vfprintf vsprintf vsnprintf dprintf asprintf puts fputs putchar fputc putc
fwrite fflush fclose fopen freopen fseek ftell rewind fgetc getc getchar ungetc feof ferror clearerr perror
strlen strnlen strcmp strncmp strcasecmp strncasecmp strcoll strchr strrchr strstr strpbrk strspn strcspn strtok
strcpy strncpy strcat strncat strdup strndup memchr memcmp memset bzero strerror stpcpy
malloc calloc realloc reallocarray free aligned_alloc posix_memalign
atoi atol atoll atof strtol strtoul strtoll strtoull strtod strtof strtold abs labs llabs div ldiv
isalpha isdigit isalnum isspace isupper islower isprint ispunct isxdigit iscntrl isgraph toupper tolower
qsort bsearch atexit at_quick_exit on_exit signal raise exit _exit abort getenv setenv system
time clock difftime mktime localtime gmtime strftime rand srand random srandom
sqrt pow sin cos tan atan atan2 exp log log10 floor ceil fabs fmod ldexp frexp modf
setjmp longjmp _setjmp __sigsetjmp sigsetjmp siglongjmp assert __assert_fail __errno_location
open close read write lseek getpid sleep usleep nanosleep
va_start va_end va_copy expect unreachable trap bswap16 bswap32 bswap64 clz ctz popcount
""".split())
_CALLBACKS = frozenset("qsort bsearch atexit at_quick_exit on_exit signal sigset".split())
_ALLOC = frozenset("malloc calloc realloc reallocarray strdup strndup aligned_alloc".split())
_COPY = frozenset("memcpy memmove mempcpy".split())
_RET_UNKNOWN = frozenset("signal sigset bsd_signal dlsym GetProcAddress".split())
_PREFIXES = ("__builtin___", "__builtin_", "__isoc99_", "__isoc23_")
_NUMBERED = re.compile(r"^(?P<base>.*)#(?P<n>\d+)$")


def _external_name(name):
    for prefix in _PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    if name.endswith("_chk"):
        name = name[:-4]
    if name.startswith("__") and name[2:] in _NO_EXPOSE | _COPY:
        name = name[2:]
    return name


def _decode(item):
    if isinstance(item, tuple):
        if len(item) == 2 and item[0] == "n" and isinstance(item[1], str):
            return item[1]
        return tuple(_decode(x) for x in item)
    return item


def remap_facts(facts, mapping):
    """Facts of one unit with its node IDs replaced through ``mapping`` (used by the project merge)."""
    def walk(item):
        if isinstance(item, tuple):
            if len(item) == 2 and item[0] == "n" and isinstance(item[1], str):
                return ("n", mapping.get(item[1], item[1]))
            return tuple(walk(x) for x in item)
        return item
    return [walk(fact) for fact in facts]


def _strip(g):
    """Remove what an earlier run wrote (the solver is idempotent: run it again after a merge)."""
    for node, data in list(g.nodes(data=True)):
        if data["kind"] != M.CALL or data.get("resolved") != M.FUNCPTR:
            continue
        for _, target, key, edge in list(g.out_edges(node, keys=True, data=True)):
            if edge["layer"] != M.CALL_LAYER:
                continue
            stale = edge.get("resolution") == M.INDIRECT
            if edge.get("certainty") == M.UNRESOLVED_CALL and g.nodes[target]["kind"] == M.UNRESOLVED \
                    and g.nodes[target].get("what") == M.WHAT_CALLEE \
                    and g.nodes[target].get("reason") in (M.REASON_NO_ASSIGNMENT, M.REASON_UNTYPED_CALLEE):
                stale = True
            if stale:
                g.remove_edge(node, target, key)
                if g.nodes[target]["kind"] == M.UNRESOLVED and g.degree(target) == 0:
                    g.remove_node(target)
        data["reason"] = ""
        data.pop("indirect", None)


class _Solver:
    def __init__(self, g, facts):
        self.g = g
        self.facts = [_decode(f) for f in facts]
        self.vals = defaultdict(dict)       # container -> {("f", func): site | ("a", container): None}
        self.opens = defaultdict(set)       # container -> reasons its content is not closed
        self.flow = defaultdict(set)        # container -> containers its values (and openness) reach
        self.open_flow = defaultdict(set)   # container -> containers only its openness reaches
        self.hooks = defaultdict(list)      # container -> [callback(new values, new reasons)]
        self.delta = {}
        self.dirty = deque()
        self.queued = set()
        self.params = defaultdict(dict)     # func -> {index: tag}
        self.members = {}
        self.fields = defaultdict(list)     # member name -> [container]
        self.addr = defaultdict(list)
        self.sigs = defaultdict(list)
        self.exposed = set()
        self.escaped = set()
        self.temp = 0
        self.icalls = {}
        self.bound = set()
        self.external_done = set()
        self.reasons_seen = set()
        self.wild = set()
        self.plain = set()                  # containers of pointers to objects: a function never lives there

    # -- the set machinery ------------------------------------------------------
    def defined(self, func):
        data = self.g.nodes.get(func)
        return data is not None and data["kind"] == M.FUNC and bool(data.get("is_definition"))

    def _mark(self, cont):
        if cont not in self.queued:
            self.queued.add(cont)
            self.dirty.append(cont)

    def push(self, cont, item, site=None):
        values = self.vals[cont]
        if item in values or (item[0] == "f" and cont in self.plain):
            return
        values[item] = site
        self.delta.setdefault(cont, ({}, set()))[0][item] = site
        self._mark(cont)

    def open(self, cont, reason):
        reasons = self.opens[cont]
        if reason in reasons:
            return
        reasons.add(reason)
        self.delta.setdefault(cont, ({}, set()))[1].add(reason)
        self._mark(cont)

    def edge(self, src, dst):
        if src == dst or dst in self.flow[src]:
            return
        self.flow[src].add(dst)
        for item, site in list(self.vals[src].items()):
            self.push(dst, item, site)
        for reason in list(self.opens[src]):
            self.open(dst, reason)

    def open_edge(self, src, dst):
        if dst in self.open_flow[src]:
            return
        self.open_flow[src].add(dst)
        for reason in list(self.opens[src]):
            self.open(dst, reason)

    def hook(self, cont, callback):
        self.hooks[cont].append(callback)
        if self.vals[cont] or self.opens[cont]:
            callback(dict(self.vals[cont]), set(self.opens[cont]))

    def run(self):
        while self.dirty:
            cont = self.dirty.popleft()
            self.queued.discard(cont)
            values, reasons = self.delta.pop(cont, ({}, set()))
            for dst in list(self.flow[cont]):
                for item, site in values.items():
                    self.push(dst, item, site)
                for reason in reasons:
                    self.open(dst, reason)
            for dst in list(self.open_flow[cont]):
                for reason in reasons:
                    self.open(dst, reason)
            for callback in list(self.hooks[cont]):
                callback(values, reasons)

    def feed(self, cont, terms):
        for term in terms:
            kind = term[0]
            if kind == "f":
                self.push(cont, ("f", term[1]), term[2])
            elif kind == "a":
                self.push(cont, ("a", term[1]))
            elif kind == "c":
                self.edge(term[1], cont)
            elif kind == "x":
                self.open(cont, term[1])
                self.push(cont, ("a", TOP))

    def pseudo(self, terms):
        self.temp += 1
        cont = ("t", self.temp)
        self.feed(cont, terms)
        return cont

    # -- exposure ---------------------------------------------------------------
    def expose(self, tag, depth=0):
        """Memory of struct ``tag`` was given to (or came from) outside code: its members are unknown."""
        if tag is None or tag[0] != "s" or tag[1] in self.exposed:
            return
        self.exposed.add(tag[1])
        for cont, inner in self.members.get(tag[1], ()):
            if cont is not None:
                self.open(cont, M.WHY_EXPOSED)
                self.edge(cont, XESC)
            if inner is not None:
                self.expose(("s", inner))

    def escape(self, func):
        """``func`` may be called by outside code with arguments we know nothing about."""
        if func in self.escaped:
            return
        self.escaped.add(func)
        if not self.defined(func):
            return
        for index, tag in self.params.get(func, {}).items():
            cont = ("p", func, index)
            self.open(cont, M.WHY_EXTERNAL_CALLER)
            if tag is not None and tag[0] == "s":
                self.expose(tag)
            elif tag in (("v",), ("p",)):
                self.push(cont, ("a", TOP))

    def on_sink(self, values, reasons):
        for item in values:
            if item[0] == "f":
                self.escape(item[1])
            elif item[0] == "a":
                pass

    def on_xsink(self, values, reasons):
        for item in values:
            if item[0] == "f":
                self.escape(item[1])
            elif item[0] == "a" and item[1] != TOP:
                self.open(item[1], M.WHY_EXPOSED)
                self.edge(item[1], XESC)

    # -- calls ------------------------------------------------------------------
    def external(self, func, name, args, tags, ret_tag, result):
        """A call of a function with no definition in the analyzed code (by name ``name``)."""
        base = _external_name(name)
        if base not in _NO_EXPOSE or base in _CALLBACKS:     # (snprintf("%p", f) does not call f)
            for cont in args:
                self.edge(cont, ESC)
        if base in _NO_EXPOSE:
            pass
        elif base in _COPY and len(tags) >= 2:
            if tags[0] is None or tags[0][0] == "d" or (tags[0] == tags[1] and tags[0][0] == "s"):
                pass                           # bytes, or two objects of one struct type (members are per type)
            elif tags[0][0] in ("p", "v"):
                self.copy_contents(args[0], args[1])     # what the source points to flows into the destination
            else:
                self.edge(args[0], XESC)
                self.expose(tags[0])
        else:
            for cont, tag in zip(args, tags):
                self.edge(cont, XESC)
                if tag is not None and tag[0] == "s":
                    self.expose(tag)
        if result is None:
            return
        if base in _ALLOC:
            self.push(result, ("a", TOP))
            for cont in args:                # realloc: the old block's pointer
                self.edge(cont, result)
        elif ret_tag is not None and ret_tag[0] == "s" and base not in _NO_EXPOSE:
            self.expose(ret_tag)
        elif ret_tag in (("v",), ("p",)):
            if base in _RET_UNKNOWN or base not in _NO_EXPOSE:
                self.open(result, M.WHY_EXTERNAL_RETURN)
                self.push(result, ("a", TOP))
            else:                            # bsearch, memchr … : a pointer into what it was given
                for cont in args:
                    self.edge(cont, result)

    def copy_contents(self, dst, src):
        """``memcpy(dst, src, n)`` of pointers or unknown memory: the contents of what ``src`` points to flow
        into what ``dst`` points to."""
        targets, sources = set(), set()

        def on_dst(values, reasons):
            for item in values:
                if item[0] == "a" and item[1] not in targets:
                    targets.add(item[1])
                    for source in list(sources):
                        self.edge(source, item[1])

        def on_src(values, reasons):
            for item in values:
                if item[0] == "a" and item[1] not in sources:
                    sources.add(item[1])
                    for target in list(targets):
                        self.edge(item[1], target)

        self.hook(dst, on_dst)
        self.hook(src, on_src)

    def bind(self, call, func, args, tags, ret_tag, nargs, result):
        """The call ``call`` reaches ``func`` with these argument containers."""
        key = (call, func)
        if key in self.bound:
            return
        self.bound.add(key)
        if self.defined(func):
            count = len(self.params.get(func, {}))
            for index, cont in enumerate(args[:count]):
                self.edge(cont, ("p", func, index))
            if result is not None:
                self.edge(("r", func), result)
            return
        name = self.g.nodes[func]["name"] if func in self.g.nodes else ""
        self.external(func, name, args, tags, ret_tag, ("r", func))
        if result is not None:
            self.edge(("r", func), result)

    def direct_target(self, call):
        for _, target, edge in self.g.out_edges(call, data=True):
            if edge["layer"] == M.CALL_LAYER and edge.get("certainty") == M.CERTAIN \
                    and self.g.nodes[target]["kind"] == M.FUNC:
                return target
        return None

    def add_dcall(self, fact):
        _, call, name, arg_terms, arg_tags, ret_tag, site = fact
        if call not in self.g.nodes:
            return
        args = [self.pseudo(terms) for terms in arg_terms]
        func = self.direct_target(call)
        if func is None:
            self.external(None, name, args, arg_tags, ret_tag, None)
            return
        self.bind(call, func, args, arg_tags, ret_tag, len(args), None)

    def add_icall(self, fact):
        (_, call, callee_terms, arg_terms, arg_tags, ret_tag, via, nargs, ret_class, pointer_result, site) = fact
        if call not in self.g.nodes:
            return
        callee = self.pseudo(callee_terms)
        args = [self.pseudo(terms) for terms in arg_terms]
        result = ("i", call) if pointer_result else None
        self.icalls[call] = {"callee": callee, "via": via, "nargs": nargs, "ret": ret_class, "args": args,
                             "site": site}
        opened = []

        def on_callee(values, reasons):
            for item in values:
                if item[0] == "f" and item[1] in self.g.nodes:
                    self.bind(call, item[1], args, arg_tags, ret_tag, nargs, result)
            if reasons and not opened:
                opened.append(True)       # the callee may be anything: the arguments leave, the result is unknown
                for cont in args:
                    self.edge(cont, XESC)
                if result is not None:
                    self.open(result, M.WHY_UNKNOWN_CALLEE)
                    self.push(result, ("a", TOP))

        self.hook(callee, on_callee)

    # -- the run ----------------------------------------------------------------
    def build(self):
        g = self.g
        library = not any(d["kind"] == M.FUNC and d["name"] == "main" and d.get("is_definition")
                          for _, d in g.nodes(data=True))
        self.library = library
        for fact in self.facts:
            kind = fact[0]
            if kind == "param":
                self.params[fact[1]][fact[2]] = fact[3]
            elif kind == "members":
                self.members[fact[1]] = fact[2]
            elif kind == "fname":
                self.fields[fact[1]].append(fact[2])
            elif kind == "addr":
                self.addr[fact[1]].append(fact[2])
            elif kind == "sig":
                self.sigs[fact[1]].append(fact[2:])
            elif kind == "dataonly":
                self.plain.update(fact[1])
        self.hook(ESC, self.on_sink)
        self.hook(XESC, self.on_xsink)
        if library:       # no main: every exported function can be called from outside
            for node, data in list(g.nodes(data=True)):
                if data["kind"] == M.FUNC and data.get("is_definition") and data.get("storage") != "static":
                    self.escape(node)
        for fact in self.facts:
            kind = fact[0]
            if kind == "sub":
                self.feed(fact[2], fact[1])
            elif kind == "ret":
                self.feed(("r", fact[1]), fact[2])
            elif kind == "load":
                self.add_load(fact)
            elif kind == "store":
                self.add_store(fact)
            elif kind == "dcall":
                self.add_dcall(fact)
            elif kind == "icall":
                self.add_icall(fact)
            elif kind == "gvar":
                data = g.nodes.get(fact[1])
                if data is not None and not data.get("is_definition"):
                    self.open(("v", fact[1]), M.WHY_EXTERNAL_VAR)
                    self.expose(fact[2])
        for cont in list(self.vals) + list(self.hooks):
            pass
        self.link_wild_members()
        self.run()

    def link_wild_members(self):
        used = {cont[1] for cont in set(self.flow) | set(self.vals) | set(self.opens)
                if isinstance(cont, tuple) and cont and cont[0] == "m"}
        for fact in self.facts:
            for item in _walk(fact):
                if isinstance(item, tuple) and len(item) == 2 and item[0] == "m":
                    used.add(item[1])
        for name in used:
            for cont in self.fields.get(name, ()):
                self.edge(cont, ("m", name))
                self.edge(("m", name), cont)

    def add_load(self, fact):
        _, loaded, pointer_terms, site = fact
        pointer = self.pseudo(pointer_terms)

        def on_pointer(values, reasons):
            for item in values:
                if item[0] == "a":
                    self.edge(item[1], loaded)

        self.hook(pointer, on_pointer)
        self.open_edge(pointer, loaded)

    def add_store(self, fact):
        _, pointer_terms, terms, site = fact
        pointer = self.pseudo(pointer_terms)
        source = self.pseudo(terms)

        def on_pointer(values, reasons):
            for item in values:
                if item[0] == "a":
                    self.edge(source, item[1])

        self.hook(pointer, on_pointer)

    # -- the verdict ------------------------------------------------------------
    def compatible(self, func, info):
        sigs = self.sigs.get(func)
        if not sigs:
            return True
        for count, variadic, ret in sigs:
            if count is not None and (info["nargs"] < count if variadic else info["nargs"] != count):
                continue
            if "?" not in (ret, info["ret"]) and ret != info["ret"]:
                continue
            return True
        return False

    def universe(self):
        funcs = set(self.addr) | self.escaped
        return sorted(f for f in funcs if f in self.g.nodes and self.g.nodes[f]["kind"] == M.FUNC)

    def verdicts(self):
        universe = self.universe()
        out = {}
        for call, info in self.icalls.items():
            values = self.vals.get(info["callee"], {})
            funcs = sorted(item[1] for item in values if item[0] == "f" and item[1] in self.g.nodes)
            evidence = {f: values[("f", f)] for f in funcs}
            reasons = sorted(self.opens.get(info["callee"], ()))
            out[call] = {"funcs": funcs, "evidence": evidence, "reasons": reasons, "via": info["via"],
                         "fallback": [f for f in universe if self.compatible(f, info)] if reasons else []}
        return out


def _walk(item):
    yield item
    if isinstance(item, tuple):
        for sub in item:
            yield from _walk(sub)


def _next_numbers(g):
    counters = {}
    for node in g.nodes:
        found = _NUMBERED.match(node)
        if found:
            base = found["base"]
            counters[base] = max(counters.get(base, 0), int(found["n"]))
    return counters


def resolve_indirect(g):
    """Solve the facts of ``g`` and write the indirect call edges (see the module docstring)."""
    facts = g.graph.get(M.FP_IR_KEY)
    if facts is None:
        return g
    _strip(g)
    solver = _Solver(g, facts)
    solver.build()
    verdicts = solver.verdicts()
    from .c_builder import _LOC_KEYS, _RECORDED_KEYS
    counters = None
    total = complete = candidates = 0
    for call, verdict in verdicts.items():
        data = g.nodes[call]
        is_complete = not verdict["reasons"]
        total += 1
        complete += is_complete
        candidates += len(verdict["funcs"])
        data["indirect"] = {"complete": is_complete, "reasons": verdict["reasons"],
                            "candidates": len(verdict["funcs"]), "fallback": verdict["fallback"]}
        for func in verdict["funcs"]:
            g.add_edge(call, func, layer=M.CALL_LAYER, certainty=M.CANDIDATE, via=verdict["via"],
                       resolution=M.INDIRECT, complete=is_complete,
                       evidence=",".join(sorted({verdict["evidence"][func]} - {None})))
        if verdict["funcs"]:
            continue
        reason = M.REASON_NO_ASSIGNMENT if verdict["via"] else M.REASON_UNTYPED_CALLEE
        data["reason"] = reason
        callee = next((v for _, v, d in g.out_edges(call, data=True)
                       if d["layer"] == M.AST and d.get("role") == "callee"), None)
        source = g.nodes[callee] if callee is not None else data
        attrs = {key: source[key] for key in _LOC_KEYS if key in source}
        attrs.update({key: source[key] for key in _RECORDED_KEYS if key in source})
        if counters is None:
            counters = _next_numbers(g)
        found = _NUMBERED.match(call)
        if found:
            base = found["base"]
            counters[base] = counters.get(base, 0) + 1
            name = f"{base}#{counters[base]}"
        else:
            name = f"{call}@callee"
        attrs.update(kind=M.UNRESOLVED, name=data["callee_name"], what=M.WHAT_CALLEE, reason=reason)
        g.add_node(name, **attrs)
        g.add_edge(call, name, layer=M.CALL_LAYER, certainty=M.UNRESOLVED_CALL, via=verdict["via"])
    g.graph["indirect"] = {"whole_program": not solver.library, "calls": total, "complete": complete,
                           "candidates": candidates,
                           "address_taken": sorted(f for f in solver.addr if f in g.nodes),
                           "escaped": sorted(f for f in solver.escaped if f in g.nodes)}
    return g
