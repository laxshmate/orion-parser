"""What Java's name rules need to know about the flow, computed on the AST (JLS SE 21 §6.3.1, §6.3.2, §14.22, §16).

- ``Reach.bindings``: the pattern variables an expression introduces when true / when false
- ``Reach.introduced``: the ones a statement introduces for the statements behind it
- ``Reach.ends``: whether a statement can complete normally, and the jumps out of it
- ``assigned_twice``: the variables that an assignment finds not definitely unassigned, the way javac does it

Nothing is recursive in Python (generators run by ``java_constant.run``).  A condition can be a constant from outside
the file; what depends on it is ``None`` (not known) beside ``True`` and ``False``.
"""
from __future__ import annotations

from .java_constant import UNKNOWN, run

NOTHING = ((), ())
_LOOPS = frozenset(("WhileStatement", "DoWhileStatement", "ForStatement", "EnhancedForStatement"))
_SWITCHES = frozenset(("SwitchStatement", "SwitchExpression"))
_NEVER = frozenset(("ReturnStatement", "ThrowStatement", "BreakStatement", "ContinueStatement", "YieldStatement"))


def _or(a, b):
    return True if a is True or b is True else None if a is None or b is None else False


def _and(a, b):
    return False if a is False or b is False else None if a is None or b is None else True


def pattern_variables(pattern):
    """The Parameter nodes of a pattern in source order."""
    found, pending = [], [pattern]
    while pending:
        node = pending.pop()
        if node["type"] == "TypePattern":
            found.append(node["variable"])
        else:
            pending.extend(reversed(node["components"]))
    return found


def case_labels(entry):
    return entry["labels"] if entry["type"] == "SwitchGroup" else (entry["label"],)


def _has_default(node):
    return any(label["type"] == "DefaultLabel" or label.get("includesDefault")
               for entry in node["body"]["entries"] for label in case_labels(entry))


class Reach:
    def __init__(self, constant):
        self.constant = constant        # expression node -> value, None (not constant) or UNKNOWN
        self._bindings = {}
        self._ends = {}

    def truth(self, node):
        """True / False for a constant condition, None for one that is not constant, UNKNOWN."""
        value = self.constant(node)
        return value if value is None or value is UNKNOWN else value[1]

    # -- pattern variables (§6.3.1)

    def bindings(self, node):
        known = self._bindings.get(id(node))
        return run(self._bind(node)) if known is None else known

    def _bind(self, node):
        kind = node["type"]
        if kind == "InstanceOfExpression":
            test = node["test"]
            result = (tuple(pattern_variables(test)), ()) if test["type"] in ("TypePattern", "RecordPattern") else NOTHING
        elif kind == "ParenthesizedExpression":
            result = yield self._bind(node["expression"])
        elif kind == "UnaryExpression" and node["operator"] == "!":
            when_true, when_false = yield self._bind(node["operand"])
            result = when_false, when_true
        elif kind == "BinaryExpression" and node["operator"] in ("&&", "||"):
            known = self._bindings.get(id(node))
            if known is not None:
                return known
            left = yield self._bind(node["left"])
            right = yield self._bind(node["right"])
            result = (left[0] + right[0], ()) if node["operator"] == "&&" else ((), left[1] + right[1])
        else:
            return NOTHING
        self._bindings[id(node)] = result
        return result

    # -- pattern variables introduced by statements (§6.3.2)

    def introduced(self, node):
        """(Parameter nodes, certain): what is in scope behind the statement; not certain: it depends on UNKNOWN."""
        labels = set()
        while node["type"] == "LabeledStatement":
            labels.add(node["label"])
            node = node["body"]
        kind = node["type"]
        if kind == "IfStatement":
            when_true, when_false = self.bindings(node["condition"])
            if not when_true and not when_false:
                return (), True
            then, jumps = self._out(node["then"])
            other, more = (True, frozenset()) if node["else"] is None else self._out(node["else"])
            if self._leaves(jumps | more, labels):
                return (), True
            for names, stays, stops in ((when_true, then, other), (when_false, other, then)):
                if names:
                    applies = _and(stays, not stops if stops is not None else None)
                    if applies is not False:
                        return names, applies is True
            return (), True
        if kind in ("WhileStatement", "DoWhileStatement", "ForStatement"):
            condition = node["condition"]
            names = self.bindings(condition)[1] if condition is not None else ()
            if names and not self._leaves(self._out(node["body"])[1], labels | {None}):
                return names, True
        return (), True

    @staticmethod
    def _leaves(jumps, labels):
        return any(("break", label) in jumps for label in labels)

    def _out(self, body):
        """``ends`` with the jumps a ``finally`` that cannot complete swallows: §6.3.2 only asks whether there is a
        reachable break (and so does javac)."""
        alive, jumps = self.ends(body)
        return alive, jumps | self._ends[id(body)][2]

    # -- can complete normally (§14.22)

    def ends(self, node):
        """(can it complete normally, the jumps out of it as (what, label))"""
        known = self._ends.get(id(node)) or run(self._end(node))
        return known[0], known[1]

    def _list(self, statements):
        alive, jumps, cut = True, frozenset(), frozenset()
        for statement in statements:
            now, more, lost = yield self._end(statement)
            alive, jumps, cut = _and(alive, now), jumps | more, cut | lost
        return alive, jumps, cut

    def _end(self, node):
        known = self._ends.get(id(node))
        if known is None:
            known = self._ends[id(node)] = yield self._end_of(node, frozenset((None,)))
        return known

    def _end_of(self, node, own):
        kind = node["type"]
        nothing = frozenset()
        if kind in _NEVER:
            if kind == "BreakStatement" or kind == "ContinueStatement":
                return False, frozenset((("break" if kind[0] == "B" else "continue", node["label"]),)), nothing
            return False, nothing, nothing
        if kind == "Block":
            return (yield self._list(node["statements"]))
        if kind == "IfStatement":
            alive, jumps, cut = yield self._end(node["then"])
            if node["else"] is None:
                return True, jumps, cut
            other = yield self._end(node["else"])
            return _or(alive, other[0]), jumps | other[1], cut | other[2]
        if kind == "LabeledStatement":
            label = node["label"]
            alive, jumps, cut = yield self._end_of(node["body"], own | {label})
            self._ends[id(node["body"])] = alive, jumps, cut
            return _or(alive, ("break", label) in jumps), jumps - {("break", label), ("continue", label)}, cut
        if kind in _LOOPS:
            alive, jumps, cut = yield self._end(node["body"])
            again = _or(alive, any(("continue", label) in jumps for label in own))
            if kind == "EnhancedForStatement":
                ends = True
            else:
                truth = True if node["condition"] is None else self.truth(node["condition"])
                ends = False if truth is True else None if truth is UNKNOWN else True
                if kind == "DoWhileStatement":
                    ends = _and(ends, again)
            return _or(ends, ("break", None) in jumps), jumps - {("break", None), ("continue", None)}, cut
        if kind == "SwitchStatement":
            entries = node["body"]["entries"]
            last, jumps, cut, leaves = True, nothing, nothing, False
            for entry in entries:
                if entry["type"] == "SwitchGroup":
                    last, more, lost = yield self._list(entry["statements"])
                else:
                    body = entry["body"]
                    if body["type"] in ("Block", "ThrowStatement"):
                        alive, more, lost = yield self._end(body)
                    else:
                        alive, more, lost = True, nothing, nothing
                    leaves, last = _or(leaves, alive), False
                jumps, cut = jumps | more, cut | lost
            alive = _or(_or(last, leaves), ("break", None) in jumps)
            return _or(alive, self._falls_past(node)), jumps - {("break", None)}, cut
        if kind == "SynchronizedStatement":
            return (yield self._end(node["body"]))
        if kind == "TryStatement":
            alive, jumps, cut = yield self._end(node["body"])
            for clause in node["catches"]:
                now, more, lost = yield self._end(clause["body"])
                alive, jumps, cut = _or(alive, now), jumps | more, cut | lost
            if node["finally"] is not None:
                now, more, lost = yield self._end(node["finally"])
                if now is False:
                    jumps, cut = nothing, cut | jumps
                alive, jumps, cut = _and(alive, now), jumps | more, cut | lost
            return alive, jumps, cut
        return True, nothing, nothing

    @staticmethod
    def _falls_past(node):
        """Can a switch statement run none of its entries (§14.11.2: it need not be exhaustive)?"""
        qualified = True
        entries = node["body"]["entries"]
        for entry in entries:
            for label in case_labels(entry):
                if label["type"] != "CaseConstants" or label.get("includesDefault"):
                    return False                # default or a pattern: it must be exhaustive
                for value in label["values"]:
                    if value["type"] == "Literal" and value["raw"] == "null":
                        return False
                    qualified = qualified and value["type"] == "NameExpression" and "." in value["name"]
        # only constants like ``E.A``: the selector may be of an interface type, and then it must be exhaustive too
        return None if entries and qualified else True


# -- definite (un)assignment (§16) as javac computes it

class _Assigned:
    """javac's ``Flow.AssignAnalyzer`` for the variables of one body: which assignment takes "effectively final" from a
    variable.  The rules of §16 with javac's own shortcuts, which show only where no way leads (spec §5.4).

    A state is (assigned, unassigned): the variables that are definitely assigned / definitely unassigned, as bits.
    Where no way leads, every variable in scope is both."""

    def __init__(self, reach, targets, bits):
        self.reach = reach
        self.targets = targets          # id of the assigned NameExpression -> bit
        self.bits = bits                # id of the declarator -> bit
        self.live = 0                   # the variables in scope
        self.lost = 0                   # not effectively final
        self.tried = 0                  # unassigned all through the innermost try, as javac keeps it
        self.pending = []               # (what, target node, state when true, state when false)
        self.jump_targets = []          # (statement, its labels, kind)
        self.uncertain = False

    def assign(self, bit, state):
        """An assignment (javac: ``letInit``)."""
        assigned, unassigned = state
        if bit & self.lost:
            return assigned | bit, unassigned
        if not bit & unassigned:
            self.lost |= bit
        else:
            unassigned &= ~bit
            if not bit & assigned:              # javac leaves it where no way leads
                self.tried &= ~bit
        return assigned | bit, unassigned

    def declare(self, node, state):
        """A new variable; a second pass over a loop asks again whether it is effectively final."""
        bit = self.bits.get(id(node), 0)
        self.live |= bit
        self.lost &= ~bit
        return state[0] & ~bit, state[1] | bit

    def set(self, node, state):
        """A variable that has a value where it is declared: a parameter, a pattern variable."""
        bit = self.bits.get(id(node), 0)
        assigned, unassigned = self.declare(node, state)
        return assigned | bit, unassigned & ~bit

    def nowhere(self, state):
        return state[0] | self.live, state[1] | self.live

    @staticmethod
    def join(a, b):
        return a[0] & b[0], a[1] & b[1]

    # expressions: the state behind them; ``condition``: behind it when true, when false

    def condition(self, node, state):
        when_true, when_false, _ = yield self.decide(node, state)
        return when_true, when_false

    def decide(self, node, state):
        """The states when true and when false, and the value: a bool, None (not constant) or UNKNOWN.  A constant
        part cuts the way it never takes, also inside a condition that is not constant."""
        kind = node["type"]
        operator = node.get("operator")
        if kind == "ParenthesizedExpression":
            return (yield self.decide(node["expression"], state))
        if kind == "UnaryExpression" and operator == "!":
            when_true, when_false, truth = yield self.decide(node["operand"], state)
            return when_false, when_true, truth if truth is None or truth is UNKNOWN else not truth
        if kind == "BinaryExpression" and operator in ("&&", "||"):
            left = yield self.decide(node["left"], state)
            if operator == "&&":
                right = yield self.decide(node["right"], left[0])
                states = right[0], self.join(left[1], right[1])
            else:
                right = yield self.decide(node["right"], left[1])
                states = self.join(left[0], right[0]), right[1]
            values = left[2], right[2]
        elif kind == "ConditionalExpression":
            test = yield self.decide(node["condition"], state)
            then = yield self.decide(node["then"], test[0])
            other = yield self.decide(node["else"], test[1])
            states = self.join(then[0], other[0]), self.join(then[1], other[1])
            values = test[2], then[2], other[2]
        elif kind == "SwitchExpression":
            return *(yield self.switch(node, state)), None
        else:
            truth = self.reach.truth(node)
            after = yield self.expression(node, state)
            states, values = (after, after), (truth,)
        if None in values:
            return *states, None
        if UNKNOWN in values:
            self.uncertain = True
            return *states, UNKNOWN
        if len(values) == 3:
            truth = values[1] if values[0] else values[2]
        elif len(values) == 2:
            truth = values[0] and values[1] if operator == "&&" else values[0] or values[1]
        never = self.nowhere(state)
        return (state, never, True) if truth else (never, state, False)

    def expression(self, node, state):
        if node is None or id(node) not in self.inside:
            return state
        kind = node["type"]
        if kind == "AssignmentExpression" or kind == "UnaryExpression" and node["operator"] in ("++", "--"):
            assignment = kind == "AssignmentExpression"
            target = node["left"] if assignment else node["operand"]
            while target["type"] == "ParenthesizedExpression":
                target = target["expression"]
            if target["type"] != "NameExpression":
                state = yield self.expression(target, state)
            if assignment:
                state = yield self.expression(node["right"], state)
            bit = self.targets.get(id(target), 0)
            return self.assign(bit, state) if bit else state
        if kind == "Parameter":                 # a pattern variable: assigned where it is declared
            return self.set(node, state)
        if kind == "BinaryExpression" and node["operator"] in ("&&", "||") or kind == "ConditionalExpression" \
                or kind == "UnaryExpression" and node["operator"] == "!" or kind == "SwitchExpression":
            return self.join(*(yield self.condition(node, state)))
        for child in self.inside[id(node)]:
            state = yield self.expression(child, state)
        return state

    # statements

    def statements(self, nodes, state):
        for node in nodes:
            state = yield self.statement(node, state)
        return state

    def leave(self, target, what, when_true, when_false=None):
        """The states when true and when false, joined with the ones of the jumps to a statement."""
        when_false = when_true if when_false is None else when_false
        rest = []
        for jump in self.pending:
            if jump[0] == what and jump[1] is target:
                when_true, when_false = self.join(when_true, jump[2]), self.join(when_false, jump[3])
            else:
                rest.append(jump)
        self.pending = rest
        return when_true, when_false

    def jump(self, what, label, when_true, when_false=None):
        target = None
        for target, labels, kind in reversed(self.jump_targets):
            if label is not None:
                if label in labels:
                    if what == "break" and kind != "label":
                        continue                # the labelled statement itself is around it
                    if what == "continue" and kind == "label":
                        continue
                    break
            elif what == "yield":
                if kind == "SwitchExpression":
                    break
            elif kind in _LOOPS or what == "break" and kind == "SwitchStatement":
                break
        self.pending.append((what, target, when_true, when_true if when_false is None else when_false))
        return self.nowhere(when_true)

    def loop(self, node, state, labels):
        """The body once, and once more when it assigns a variable that was unassigned before.  Like javac, the state
        behind a loop is that of the first time (so an assignment that is never reached in the body is not seen
        there); only the enhanced ``for`` has the end of the last one."""
        kind = node["type"]
        body = node["body"]
        self.jump_targets.append((node, labels, kind))
        saved, self.pending = self.pending, []
        live = self.live
        after, start = None, state
        if kind == "EnhancedForStatement":
            state = self.assign(self.bits.get(id(node["variable"]), 0), state)
        while True:
            entry = state[1]
            self.live = live
            if kind == "DoWhileStatement":
                end = self.leave(node, "continue", (yield self.statement(body, state)))[0]
                back, skip = yield self.condition(node["condition"], end)
            else:
                if kind == "EnhancedForStatement":
                    inner, skip = state, state
                elif node["condition"] is None:
                    inner, skip = state, self.nowhere(state)
                else:
                    inner, skip = yield self.condition(node["condition"], state)
                back = self.leave(node, "continue", (yield self.statement(body, inner)))[0]
                for update in node.get("update", ()):
                    back = yield self.expression(update, back)
            if after is None:
                after = skip
                again = entry & live & ~back[1] != 0
                state = back[0], entry & back[1]
                if again:
                    continue
            break
        if kind == "EnhancedForStatement":
            after = start[0], start[1] & back[1]
        self.live = live
        self.jump_targets.pop()
        after = self.leave(node, "break", after)[0]
        self.pending = saved + self.pending
        return after

    def switch(self, node, state):
        """The states when true and when false (the same ones for a statement)."""
        kind = node["type"]
        saved, self.pending = self.pending, []
        live = self.live
        start = yield self.expression(node["selector"], state)
        self.jump_targets.append((node, (), kind))
        now = start
        for entry in node["body"]["entries"]:
            now = start[0], now[1] & start[1]
            for label in case_labels(entry):
                if label["type"] == "CasePattern":
                    now = yield self.expression(label["pattern"], now)
                if label.get("guard") is not None:
                    now = (yield self.condition(label["guard"], now))[0]
            if entry["type"] == "SwitchGroup":
                now = yield self.statements(entry["statements"], now)
                for statement in entry["statements"]:       # its variables are new at every later label
                    if statement["type"] == "LocalVariableDeclaration":
                        for variable in statement["variables"]:
                            bit = self.bits.get(id(variable), 0)
                            start = start[0] & ~bit, start[1] | bit
                continue
            body = entry["body"]
            if body["type"] in ("Block", "ThrowStatement"):
                now = yield self.statement(body, now)
                if kind == "SwitchStatement":
                    now = self.jump("break", None, now)
            elif kind == "SwitchStatement":
                now = self.jump("break", None, (yield self.expression(body, now)))
            else:
                now = self.jump("yield", None, *(yield self.condition(body, now)))
        if kind == "SwitchStatement" and self.reach._falls_past(node) is not False:
            now = start[0], now[1] & start[1]
        self.jump_targets.pop()
        after = self.leave(node, "break" if kind == "SwitchStatement" else "yield", now)
        self.pending = saved + self.pending
        self.live = live
        return after

    def attempt(self, node, state):
        saved, self.pending = self.pending, []
        live, before = self.live, self.tried
        start, self.tried = state, state[1]
        for resource in node["resources"]:
            if resource["type"] == "LocalVariableDeclaration":
                state = yield self.statement(resource, state)
            else:
                state = yield self.expression(resource, state)
        end = yield self.statement(node["body"], state)
        self.tried &= end[1]
        thrown = start[0], self.tried
        for clause in node["catches"]:
            end = self.join(end, (yield self.statement(clause["body"], self.set(clause["parameter"], thrown))))
        if node["finally"] is None:
            state, self.pending = end, saved + self.pending
        else:
            jumps, self.pending = self.pending, saved
            state = yield self.statement(node["finally"], (start[0], self.tried))
            completes = self.reach.ends(node["finally"])[0]
            self.uncertain |= completes is None
            if completes is not False:          # otherwise nothing leaves the try but through here
                done = state
                state = done[0] | end[0], done[1] & end[1]
                self.pending += [(what, target, *((s[0] | state[0], s[1] & state[1]) for s in states))
                                 for what, target, *states in jumps]
        self.tried &= before & state[1]
        self.live = live
        return state

    def statement(self, node, state):
        kind = node["type"]
        if kind == "Block":
            live = self.live
            state = yield self.statements(node["statements"], state)
            self.live = live
            return state
        if kind == "ExpressionStatement":
            return (yield self.expression(node["expression"], state))
        if kind == "LocalVariableDeclaration":
            for variable in node["variables"]:
                state = self.declare(variable, state)
                if variable["initializer"] is not None:     # it can assign the variable itself
                    state = yield self.expression(variable["initializer"], state)
                    bit = self.bits.get(id(variable), 0)
                    state = self.assign(bit, state) if bit else state
            return state
        if kind == "IfStatement":
            after = None
            while True:                         # an ``else if`` chain is one loop
                when_true, when_false = yield self.condition(node["condition"], state)
                then = yield self.statement(node["then"], when_true)
                after = then if after is None else self.join(after, then)
                node, state = node["else"], when_false
                if node is None:
                    return self.join(after, state)
                if node["type"] != "IfStatement":
                    return self.join(after, (yield self.statement(node, state)))
        if kind == "LabeledStatement":
            labels, body = {node["label"]}, node["body"]
            while body["type"] == "LabeledStatement":
                labels.add(body["label"])
                body = body["body"]
            live = self.live
            self.jump_targets.append((node, labels, "label"))
            if body["type"] in _LOOPS:
                state = yield self.loop(body, (yield self.start(body, state)), labels)
            else:
                state = yield self.statement(body, state)
            self.jump_targets.pop()
            self.live = live
            return self.leave(node, "break", state)[0]
        if kind in _LOOPS:
            live = self.live
            state = yield self.loop(node, (yield self.start(node, state)), ())
            self.live = live
            return state
        if kind == "SwitchStatement":
            return (yield self.switch(node, state))[0]
        if kind == "TryStatement":
            return (yield self.attempt(node, state))
        if kind == "SynchronizedStatement":
            state = yield self.expression(node["monitor"], state)
            return (yield self.statement(node["body"], state))
        if kind == "AssertStatement":
            when_true, when_false = yield self.condition(node["condition"], state)
            if node["detail"] is not None:
                yield self.expression(node["detail"], when_false)
            return state[0], state[1] & when_true[1]
        if kind == "YieldStatement":
            return self.jump("yield", None, *(yield self.condition(node["expression"], state)))
        if kind in ("ReturnStatement", "ThrowStatement"):
            return self.nowhere((yield self.expression(node["expression"], state)))
        if kind in ("BreakStatement", "ContinueStatement"):
            return self.jump("break" if kind[0] == "B" else "continue", node["label"], state)
        if kind == "ConstructorInvocation":
            state = yield self.expression(node.get("qualifier"), state)
            for argument in node["arguments"]:
                state = yield self.expression(argument, state)
        return state                            # a local class, an empty statement

    def start(self, node, state):
        """What a loop does once, before it."""
        if node["type"] == "EnhancedForStatement":
            return (yield self.expression(node["iterable"], self.declare(node["variable"], state)))
        init = node.get("init", ())
        if init.__class__ is dict:
            return (yield self.statement(init, state))
        for expression in init:
            state = yield self.expression(expression, state)
        return state


def assigned_twice(reach, body, first, targets, bits, children):
    """The bits of the variables that are not effectively final for an assignment in ``body``, and whether a condition
    that is constant outside the file may change the answer.

    ``body``: a statement or an expression; ``first``: the bits of the parameters; ``targets``: id of an assigned name
    -> bit; ``bits``: id of a declaration -> bit; ``children(node)``: the child nodes in source order.
    """
    flow = _Assigned(reach, targets, bits)
    inside = flow.inside = {}                   # expressions with an assignment -> their children that have one
    order, pending = [], [(body, None)]
    parents = {}
    while pending:
        node, parent = pending.pop()
        parents[id(node)] = parent
        order.append(node)
        if node["type"] not in ("LambdaExpression", "ClassDeclaration", "InterfaceDeclaration", "RecordDeclaration",
                                "EnumDeclaration"):
            pending.extend((child, node) for child in children(node))
    for node in reversed(order):                # the last child of a node comes first in ``order``
        if id(node) in targets or id(node) in bits or id(node) in inside:
            inside.setdefault(id(node), [])
            parent = parents[id(node)]
            if parent is not None:
                inside.setdefault(id(parent), []).append(node)
    for found in inside.values():
        found.sort(key=lambda child: child["range"][0])
    flow.live = first
    state = first, 0
    run(flow.statement(body, state) if body["type"] == "Block" else flow.expression(body, state))
    return flow.lost, flow.uncertain
