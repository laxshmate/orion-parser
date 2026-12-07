"""Inputs that make a statement raise where the test wants it (check_py_flow_runtime.py: every cfg edge, the
implicit exception edges too, must be taken by some input).

``X(**ops)``: an object whose operators answer as told -- ``X(lt=False, eq=True)`` compares less-than as False
and equal as True; an operator not given raises ``Oops`` (so ``X()`` fails at its first use).  A value that is an
exception class is raised instead of returned; a dict answers by the operand (``X(lt={0: False})``: ``x < 0`` is
False, ``x < 10`` raises).

``Ctx(mode)``: a context manager -- ``"ok"``, ``"enter"`` (``__enter__`` raises), ``"exit"`` (``__exit__``
raises), ``"swallow"`` (``__exit__`` returns True: the body's exception is swallowed); ``value`` is what
``__enter__`` returns.

``Seq(items, fail_at=None)``: an iterable whose iterator raises ``Oops`` instead of yielding item ``fail_at``.

``After(n, value)``: for an operator of ``X`` -- answers ``value`` n times, then raises.
"""


class Oops(Exception):
    pass


class X:
    def __init__(self, **ops):
        self.__dict__["_ops"] = ops

    def __deepcopy__(self, memo):
        import copy
        return X(**copy.deepcopy(self.__dict__["_ops"], memo))

    def _do(self, name, *args):
        ops = self.__dict__["_ops"]
        if name not in ops:
            raise Oops(name)
        value = ops[name]
        if isinstance(value, dict):
            value = value.get(args[0] if args else None, Oops)
        if isinstance(value, type) and issubclass(value, BaseException):
            raise value(name)
        if callable(value) and not isinstance(value, X):
            return value(*args)
        return value

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self._do(name)

    def __lt__(self, other):
        return self._do("lt", other)

    def __le__(self, other):
        return self._do("le", other)

    def __gt__(self, other):
        return self._do("gt", other)

    def __ge__(self, other):
        return self._do("ge", other)

    def __eq__(self, other):
        return self._do("eq", other)

    def __ne__(self, other):
        return self._do("ne", other)

    def __bool__(self):
        return self._do("bool")

    def __add__(self, other):
        return self._do("add", other)

    def __radd__(self, other):
        return self._do("add", other)

    def __iadd__(self, other):
        return self._do("add", other)

    def __sub__(self, other):
        return self._do("sub", other)

    def __rsub__(self, other):
        return self._do("sub", other)

    def __mul__(self, other):
        return self._do("mul", other)

    def __rmul__(self, other):
        return self._do("mul", other)

    def __floordiv__(self, other):
        return self._do("floordiv", other)

    def __rfloordiv__(self, other):
        return self._do("floordiv", other)

    def __mod__(self, other):
        return self._do("mod", other)

    def __neg__(self):
        return self._do("neg")

    def __len__(self):
        return self._do("len")

    def __iter__(self):
        return self._do("iter")

    def __getitem__(self, key):
        return self._do("getitem", key)

    def __setitem__(self, key, value):
        return self._do("setitem", key, value)

    def __delitem__(self, key):
        return self._do("delitem", key)

    def __contains__(self, item):
        return self._do("contains", item)

    def __call__(self, *args):
        return self._do("call", *args)

    def __hash__(self):
        return self._do("hash")

    def __index__(self):
        return self._do("index")

    def __int__(self):
        return self._do("int")

    def __str__(self):
        return self._do("str")

    def __format__(self, spec):
        return self._do("format", spec)

    def __repr__(self):
        return "X"


class Ctx:
    def __init__(self, mode="ok", value=None):
        self.mode = mode
        self.value = value

    def __deepcopy__(self, memo):
        return type(self)(self.mode, self.value)

    def __enter__(self):
        if self.mode == "enter":
            raise Oops("enter")
        return self.value

    def __exit__(self, *exc):
        if self.mode == "exit":
            raise Oops("exit")
        return self.mode == "swallow"


class ACtx(Ctx):
    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, *exc):
        return self.__exit__(*exc)


class Seq:
    def __init__(self, items, fail_at=None):
        self.items = list(items)
        self.fail_at = fail_at

    def __deepcopy__(self, memo):
        return type(self)(self.items, self.fail_at)

    def __iter__(self):
        for k, item in enumerate(self.items):
            if k == self.fail_at:
                raise Oops("iter")
            yield item
        if self.fail_at is not None and self.fail_at >= len(self.items):
            raise Oops("iter")


class ASeq(Seq):
    def __aiter__(self):
        self._it = iter(self)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None


def fail(*args):
    raise Oops("fail")


class After:
    """A callable answering ``value`` ``n`` times, then raising ``Oops`` (an operator that fails the n+1-th time)."""

    def __init__(self, n, value=True):
        self.n = n
        self.value = value

    def __call__(self, *args):
        if self.n <= 0:
            raise Oops("after")
        self.n -= 1
        return self.value


def sink(*args):
    """A do-nothing callable (``X(append=After(1, sink))``: one ``x.append(...)`` works, the next fails)."""
    return None


class BadLen(list):
    """A list whose len() works ``ok`` times, then fails (a sequence pattern's GET_LEN)."""

    def __init__(self, items=(), ok=0):
        super().__init__(items)
        self.ok = ok

    def __deepcopy__(self, memo):
        return BadLen(list(list.__iter__(self)), self.ok)

    def __len__(self):
        if self.ok <= 0:
            raise Oops("len")
        self.ok -= 1
        return list.__len__(self)


class BadMap(dict):
    """A dict whose len() works ``ok`` times, then fails (a mapping pattern's GET_LEN)."""

    def __init__(self, items=(), ok=0):
        super().__init__(items)
        self.ok = ok

    def __deepcopy__(self, memo):
        return BadMap(list(dict.items(self)), self.ok)

    def __len__(self):
        if self.ok <= 0:
            raise Oops("len")
        self.ok -= 1
        return dict.__len__(self)


class BadClass:
    """An object whose ``__class__`` is ``object`` ``after`` times, then fails (isinstance() in a class pattern
    looks it up)."""

    def __init__(self, after=0):
        self.after = after

    def __deepcopy__(self, memo):
        return BadClass(self.after)

    @property
    def __class__(self):
        if self.after <= 0:
            raise Oops("__class__")
        self.after -= 1
        return object


class BadInt(int):
    """An int whose ``<`` fails."""

    def __lt__(self, other):
        raise Oops("lt")


class Mimic:
    """Passes for an instance of ``cls`` (its ``__class__``); its attributes ``attrs`` answer ``n`` lookups in all,
    then fail (a class pattern's MATCH_CLASS reads them)."""

    def __init__(self, cls, n, **attrs):
        object.__setattr__(self, "_m", (cls, [n], attrs))

    def __deepcopy__(self, memo):
        cls, n, attrs = object.__getattribute__(self, "_m")
        return Mimic(cls, n[0], **attrs)

    @property
    def __class__(self):
        return object.__getattribute__(self, "_m")[0]

    def __getattr__(self, name):
        cls, n, attrs = object.__getattribute__(self, "_m")
        if name not in attrs:
            raise AttributeError(name)
        if n[0] <= 0:
            raise Oops(name)
        n[0] -= 1
        return attrs[name]


class Items:
    """A callable giving an iterator over ``seq`` each time (``X(iter=Items((1, 2)))``)."""

    def __init__(self, seq):
        self.seq = tuple(seq)

    def __call__(self, *args):
        return iter(self.seq)


def one():
    return 1


def key_error():
    return {}[1]


def index_error():
    return [][1]
