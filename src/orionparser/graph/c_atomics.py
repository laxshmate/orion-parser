"""The atomic builtins of the C graph builder (docs/specs/c-property-graph-spec.md §12.21.2, audit 8 R10): Clang
18.1.8's Sema::BuildAtomicExpr (``__atomic_*``, ``__c11_atomic_*``) and Sema::SemaBuiltinAtomicOverloaded
(``__sync_*``), which check these calls by hand (their Builtins.def type strings are "v." with custom type
checking): the argument count, the address argument (a pointer; to an _Atomic type for ``__c11``, to an integer
or a pointer for the ``_n`` forms and ``__sync``, to a type the arithmetic allows, to a trivially copyable type,
not to a const one where it is written; ``__sync`` by the size of the pointee), then every other argument
converted as by assignment to the type the first one gives it.  Every diagnostic is an ``err_`` at the builtin's
name, except the argument count (Clang's checkArgCount places) and the conversions (at the argument).  The
types of the calls (their results) follow the same rules.  Mixin of CGraphBuilder, after TypeChecks and
DeclChecks."""
from __future__ import annotations

import re

from .c_types import B, quals_of, unqual

# the forms of BuildAtomicExpr: (number of arguments, number of value arguments)
_FORMS = {"Init": (2, 1), "Load": (2, 0), "LoadCopy": (3, 1), "Copy": (3, 1), "Arithmetic": (3, 1), "Xchg": (3, 1),
          "GNUXchg": (4, 2), "C11CmpXchg": (5, 2), "GNUCmpXchg": (6, 3)}
_POINTER, _FP = 1, 2


def atomic_form(name):
    """(form, C11, the _n form, allowed arithmetic types) of an ``__atomic_*`` / ``__c11_atomic_*`` builtin that
    BuildAtomicExpr checks, or None."""
    c11 = name.startswith("__c11_atomic_")
    if c11:
        op = name[len("__c11_atomic_"):]
    elif name.startswith("__atomic_"):
        op = name[len("__atomic_"):]
    else:
        return None
    n = op in ("load_n", "store_n", "exchange_n", "compare_exchange_n")
    if c11:
        table = {"init": "Init", "load": "Load", "store": "Copy", "exchange": "Xchg",
                 "compare_exchange_strong": "C11CmpXchg", "compare_exchange_weak": "C11CmpXchg"}
        arithmetic = {"fetch_add": _POINTER | _FP, "fetch_sub": _POINTER | _FP, "fetch_max": _FP, "fetch_min": _FP,
                      "fetch_and": 0, "fetch_or": 0, "fetch_xor": 0, "fetch_nand": 0}
    else:
        table = {"load_n": "Load", "load": "LoadCopy", "store": "Copy", "store_n": "Copy", "exchange_n": "Xchg",
                 "exchange": "GNUXchg", "compare_exchange": "GNUCmpXchg", "compare_exchange_n": "GNUCmpXchg"}
        arithmetic = {}
        for word in ("add", "sub"):
            arithmetic[f"fetch_{word}"] = arithmetic[f"{word}_fetch"] = _POINTER | _FP
        for word in ("max", "min"):
            arithmetic[f"fetch_{word}"] = arithmetic[f"{word}_fetch"] = _FP
        for word in ("and", "or", "xor", "nand"):
            arithmetic[f"fetch_{word}"] = arithmetic[f"{word}_fetch"] = 0
    if op in table:
        return table[op], c11, n, 0
    if op in arithmetic:
        return "Arithmetic", c11, n, arithmetic[op]
    return None


# the overloaded __sync builtins (SemaBuiltinAtomicOverloaded): name → the number of value arguments
_SYNC = {}
for _word in ("add", "sub", "or", "and", "xor", "nand"):
    _SYNC[f"fetch_and_{_word}"] = _SYNC[f"{_word}_and_fetch"] = 1
_SYNC.update({"val_compare_and_swap": 2, "bool_compare_and_swap": 2, "lock_test_and_set": 1, "lock_release": 0,
              "swap": 1})
_SYNC_NAME = re.compile(r"__sync_(\w+?)(?:_(?:1|2|4|8|16))?$")


def sync_fixed(name):
    """The number of value arguments of an overloaded ``__sync_*`` builtin (its sized forms ``_1`` … ``_16``
    too: Clang picks the size from the pointee), or None."""
    match = _SYNC_NAME.match(name)
    return _SYNC.get(match[1]) if match else None


class AtomicChecks:

    # -- the types Clang asks about ------------------------------------------------------------------------------
    def atomic_integer(self, t):
        """Type::isIntegerType: an integer type (a complete enumeration's too), not an _Atomic one."""
        if t is None or (t[0] not in ("a", "f") and "_Atomic" in t[2]):
            return False
        if t[0] == "e":
            return bool(self.nodes[t[1]].get("is_complete")) or t[1] in getattr(self, "enum_fixed", {})
        return t[0] == "b" and self.is_integer(t)

    @staticmethod
    def atomic_plain_pointer(t):
        return t is not None and t[0] == "p" and "_Atomic" not in t[2]

    def atomic_floating(self, t):
        """Type::isFloatingType (real or complex), not an _Atomic one."""
        if t is None or t[0] != "b" or "_Atomic" in t[2]:
            return False
        return self.is_floating(t) or t[1] in ("_Float128", "__float128", "_Float16", "__fp16", "__bf16")

    def atomic_trivially_copyable(self, t):
        """QualType::isTriviallyCopyableType in C (an array: its element; a complete scalar, vector or record;
        not an _Atomic type, void, a function or an incomplete type) — or None when not known."""
        if t is None:
            return None
        if t[0] == "a":
            return self.atomic_trivially_copyable(t[1])
        if t[0] == "f":
            return False
        if "_Atomic" in t[2]:
            return False
        if self.void_t(t):
            return False
        incomplete = self.incomplete(t)
        if incomplete is None:
            return None
        return not incomplete

    def atomic_scalar(self, t):
        """Type::isScalarType: arithmetic (a complete enumeration), a pointer; not an _Atomic type."""
        if t is None or t[0] in ("a", "f") or "_Atomic" in t[2]:
            return False
        if t[0] == "e":
            return self.atomic_integer(t)
        return self.is_arithmetic(t) or t[0] == "p"

    def atomic_x87(self):
        """long double is the x87 format (x86-64): atomicrmw cannot take it."""
        return self.builtin_target() == "x86"

    def ptrdiff_ft(self):
        return B("int") if self.builtin_target() == "arm" else B("long")

    def atomic_size(self, t):
        """The size in bytes of a type, or None."""
        found = self.ft_layout(t) if t is not None and t[0] not in ("a", "f") else None
        if found is None and t is not None and t[0] == "a" and isinstance(t[2], int):
            inner = self.atomic_size(t[1])
            return None if inner is None else inner * t[2]
        return found[0] if found is not None and isinstance(found[0], int) else None

    # -- __atomic_* / __c11_atomic_* (Sema::BuildAtomicExpr) ------------------------------------------------------
    def check_atomic_builtin(self, e, name, arguments, at, open_at):
        """True when an error was reported (or the call is not checked further)."""
        form = atomic_form(name)
        if form is None:
            return False
        kind, c11, n, allows = form
        count, values = _FORMS[kind]
        if not self.check_argument_count(e, arguments, count, False, open_at):
            return True
        pointer = unqual(self.value_ft(arguments[0]))      # (DefaultFunctionArrayLvalueConversion)
        if pointer is None:
            return True
        if not self.is_pointer(pointer):
            if not self.known_kind(pointer):
                return True
            self.type_reject(at, f"address argument to atomic builtin must be a pointer ({self.show(pointer)} "
                                 f"invalid)")
            return True
        atom = pointer[1]
        if atom is None:
            return True
        value = atom
        loads = kind in ("Load", "LoadCopy")
        if c11:
            if not ("_Atomic" in quals_of(atom) and atom[0] not in ("a", "f")):
                self.type_reject(at, f"address argument to atomic operation must be a pointer to _Atomic type "
                                     f"({self.show(pointer)} invalid)")
                return True
            if not loads and "const" in atom[2]:
                self.type_reject(at, f"address argument to atomic operation must be a pointer to non-const _Atomic "
                                     f"type ({self.show(pointer)} invalid)")
                return True
            value = (atom[0], atom[1], atom[2] - {"_Atomic"})
        elif not loads and atom[0] not in ("a", "f") and "const" in atom[2]:
            self.type_reject(at, f"address argument to atomic operation must be a pointer to non-const type "
                                 f"({self.show(pointer)} invalid)")
            return True
        which = "atomic " if c11 else ""
        if kind == "Arithmetic":
            allowed = self.atomic_integer(value) or (self.atomic_plain_pointer(value) and allows & _POINTER) or (
                self.atomic_floating(value) and allows & _FP
                and not (value[1] == "long double" and self.atomic_x87()))
            if not allowed:
                if not self.known_kind(value) and value[0] != "a":
                    return True
                what = ("integer, pointer or supported floating point type" if allows & _POINTER else
                        "integer or supported floating point type") if allows & _FP else "integer"
                self.type_reject(at, f"address argument to atomic operation must be a pointer to {which}{what} "
                                     f"({self.show(pointer)} invalid)")
                return True
            if c11 and self.atomic_plain_pointer(value) and value[1] is not None and self.incomplete(value[1]):
                self.type_reject(self.argument_start(arguments[0], open_at),
                                 f"incomplete type {self.show(value[1])} where a complete type is required")
                return True
        elif n and not self.atomic_integer(value) and not self.atomic_plain_pointer(value):
            if not self.known_kind(value) and value[0] not in ("a", "f"):
                return True
            self.type_reject(at, f"address argument to atomic operation must be a pointer to {which}integer or "
                                 f"pointer ({self.show(pointer)} invalid)")
            return True
        if not c11 and not self.atomic_scalar(atom):
            copyable = self.atomic_trivially_copyable(atom)
            if copyable is None:
                return True
            if not copyable:
                self.type_reject(at, f"address argument to atomic operation must be a pointer to a "
                                     f"trivially-copyable type ({self.show(pointer)} invalid)")
                return True
        # the other arguments, converted as Clang's PerformCopyInitialization does (written order)
        value = (value[0], value[1], value[2] - {"const", "volatile"}) if value[0] not in ("a", "f") else value
        by_address = not c11 and not n
        by_value = pointer if by_address else value
        for index in range(1, len(arguments)):
            if index < values + 1:
                if index == 1:
                    if kind == "Arithmetic" and self.atomic_plain_pointer(value):
                        wanted = self.ptrdiff_ft()
                    elif kind in ("Init", "Arithmetic"):
                        wanted = value
                    elif kind in ("Copy", "Xchg"):
                        wanted = by_value
                    else:
                        wanted = ("p", (value[0], value[1], value[2] - {"restrict"})
                                  if value[0] not in ("a", "f") else value, frozenset())
                elif index == 2:
                    wanted = by_value
                else:
                    wanted = B("_Bool")
            else:
                wanted = B("int")
            argument = arguments[index]
            if self.check_conversion(wanted, argument, self.argument_start(argument, open_at), "pass"):
                return True
        return False

    def atomic_result_ft(self, name, arguments):
        """The type of a call of an ``__atomic_*`` / ``__c11_atomic_*`` / overloaded ``__sync_*`` builtin, or
        None."""
        # (`__scoped_atomic_*`: the `__atomic_*` form with a memory scope argument last - the same result; audit9 U)
        form = atomic_form("__atomic_" + name[len("__scoped_atomic_"):] if name.startswith("__scoped_atomic_") else name)
        fixed = sync_fixed(name) if name.startswith("__sync_") else None
        if (form is None and fixed is None) or not arguments:
            return None
        pointer = self.value_ft(arguments[0])
        if not self.is_pointer(pointer) or pointer[1] is None or pointer[1][0] in ("a", "f"):
            return None
        atom = pointer[1]
        if form is not None:
            kind, c11 = form[0], form[1]
            value = (atom[0], atom[1], atom[2] - {"_Atomic"}) if c11 else atom
            if kind in ("Copy", "LoadCopy", "GNUXchg", "Init"):
                return B("void")
            if kind in ("C11CmpXchg", "GNUCmpXchg"):
                return B("_Bool")
            return (value[0], value[1], value[2] - {"const", "volatile"})
        if name.startswith("__sync_bool_compare_and_swap"):
            return B("_Bool")
        if name.startswith("__sync_lock_release"):
            return B("void")
        return (atom[0], atom[1], frozenset(atom[2] - {"const", "volatile", "restrict"}))

    # -- __sync_* (Sema::SemaBuiltinAtomicOverloaded) ---------------------------------------------------------
    def sync_sized_name(self, name, arguments):
        """The builtin a call of an overloaded ``__sync_*`` builtin resolves to (audit9 D7): Clang's
        SemaBuiltinAtomicOverloaded replaces the callee (written plain or with any size suffix) by the form sized by
        the pointee of the first argument (``__sync_fetch_and_add(&i, 1)`` on an int -> ``__sync_fetch_and_add_4``,
        ``__sync_fetch_and_or_4(&s, 1)`` on a short -> ``__sync_fetch_and_or_2``); the name as written when the
        call is not one or the size is not known (an invalid call, which is an error)."""
        match = _SYNC_NAME.match(name)
        if match is None or match[1] not in _SYNC or not arguments:
            return name
        pointer = unqual(self.value_ft(arguments[0]))
        if pointer is None or not self.is_pointer(pointer) or pointer[1] is None:
            return name
        value = pointer[1]
        if not self.atomic_integer(value) and not self.atomic_plain_pointer(value):
            return name
        size = self.atomic_size((value[0], value[1], frozenset()))
        if size not in (1, 2, 4, 8, 16):
            return name
        return f"__sync_{match[1]}_{size}"

    def check_sync_builtin(self, e, name, arguments, at, open_at):
        """True when an error was reported (or the call is not checked further)."""
        fixed = sync_fixed(name)
        if fixed is None:
            return False
        end = self.end_of(e)
        close = end - 1 if end is not None and self.source[end - 1] == ")" else None
        if not arguments:
            self.type_reject(close, "too few arguments to function call, expected at least 1, have 0")
            return True
        pointer = unqual(self.value_ft(arguments[0]))      # (DefaultFunctionArrayLvalueConversion)
        if pointer is None:
            return True
        if not self.is_pointer(pointer):
            if not self.known_kind(pointer):
                return True
            self.type_reject(at, f"address argument to atomic builtin must be a pointer ({self.show(pointer)} "
                                 f"invalid)")
            return True
        value = pointer[1]
        if value is None:
            return True
        if not self.atomic_integer(value) and not self.atomic_plain_pointer(value):
            if not self.known_kind(value) and value[0] not in ("a", "f"):
                return True
            self.type_reject(at, f"address argument to atomic builtin must be a pointer to integer or pointer "
                                 f"({self.show(pointer)} invalid)")
            return True
        if "const" in value[2]:
            self.type_reject(at, f"address argument to atomic builtin cannot be const-qualified "
                                 f"({self.show(pointer)} invalid)")
            return True
        value = (value[0], value[1], frozenset())
        size = self.atomic_size(value)
        if size is None:
            return True
        if size not in (1, 2, 4, 8, 16):
            self.type_reject(at, f"address argument to atomic builtin must be a pointer to 1,2,4,8 or 16 byte type "
                                 f"({self.show(pointer)} invalid)")
            return True
        if len(arguments) < 1 + fixed:
            self.type_reject(close, f"too few arguments to function call, expected at least {1 + fixed}, have "
                                    f"{len(arguments)}")
            return True
        for argument in arguments[1:1 + fixed]:
            if self.check_conversion(value, argument, self.argument_start(argument, open_at), "pass"):
                return True
        return False
