"""async: await, async for, async with, async generators, run with asyncio.run (coroutine frames suspend and resume
at every await)."""
import asyncio

from _helpers import X, ACtx, ASeq


async def value(v, d=0):
    await asyncio.sleep(d)
    return v + 0


async def await_chain(a, b):
    x = await value(a)
    y = await value(b)
    return x + y


async def await_in_branch(flag, a):
    if flag:
        r = await value(a)
    else:
        r = a
    return r


async def async_for(items, total):
    async for v in items:
        total += v
    return total


async def async_for_break(items, stop, out):
    async for v in items:
        if v == stop:
            break
        out.append(v)
    else:
        out.append("end")
    return out


async def async_with(c, d):
    async with c as v:
        r = v + d
    return r


async def async_with_return(c, d):
    async with c as v:
        if v:
            return v + d
        w = d * 2
    return w


async def agen(n, step):
    i = 0
    while i < n:
        yield i
        i += step


async def consume_agen(n, step, total):
    async for v in agen(n, step):
        total += v
    return total


async def await_in_try(a, d):
    try:
        r = await value(a)
    except TypeError:
        r = d
    return r


async def gather_two(a, b):
    xs = await asyncio.gather(value(a), value(b))
    return xs[0] + xs[1]


async def async_with_for(c, items, total):
    async with c:
        async for v in items:
            total += v
    return total


CALLS = [
    ("value", (1,)), ("value", ("a",)), ("value", (1, "d")), ("await_chain", (X(add=X()), 1)),
    ("await_chain", (1, 2)), ("await_chain", ("a", 2)), ("await_chain", (1, "b")), ("await_chain", ("a", "b")),
    ("await_in_branch", (1, 2)), ("await_in_branch", (0, 2)), ("await_in_branch", (X(), 2)),
    ("await_in_branch", (1, "a")),
    ("async_for", (ASeq([1, 2]), 0)), ("async_for", (ASeq([]), 0)), ("async_for", (None, 0)),
    ("async_for", (ASeq([1], 0), 0)), ("async_for", (ASeq(["a"]), 0)),
    ("async_for_break", (ASeq([1, 2, 3]), 2, [])), ("async_for_break", (ASeq([1]), 2, [])),
    ("async_for_break", (None, 2, [])), ("async_for_break", (ASeq([X()]), 2, [])),
    ("async_for_break", (ASeq([1]), 2, None)), ("async_for_break", (ASeq([]), 2, None)),
    ("async_with", (ACtx("ok", 1), 2)), ("async_with", (ACtx("enter"), 2)), ("async_with", (ACtx("exit", 1), 2)),
    ("async_with", (ACtx("ok", None), 2)), ("async_with", (ACtx("swallow", None), 2)), ("async_with", (None, 2)),
    ("async_with_return", (ACtx("ok", 1), 2)), ("async_with_return", (ACtx("ok", 0), 2)),
    ("async_with_return", (ACtx("exit", 1), 2)), ("async_with_return", (ACtx("ok", X()), 2)),
    ("async_with_return", (ACtx("swallow", X()), 2)), ("async_with_return", (ACtx("ok", 0), None)),
    ("async_with_return", (ACtx("enter"), 2)), ("async_with_return", (ACtx("swallow", 1), "d")),
    ("async_with_return", (ACtx("exit", 0), 2)),
    ("consume_agen", (3, 1, 0)), ("consume_agen", (0, 1, 0)), ("consume_agen", (X(), 1, 0)),
    ("consume_agen", (3, "s", 0)), ("consume_agen", (3, 1, "t")),
    ("await_in_try", (1, 0)), ("await_in_try", ("a", 0)), ("await_in_try", (X(add=ValueError), 0)),
    ("gather_two", (1, 2)), ("gather_two", ("a", 2)), ("gather_two", (X(add=X()), X(add=1))),
    ("async_with_for", (ACtx("ok"), ASeq([1, 2]), 0)), ("async_with_for", (ACtx("enter"), ASeq([1]), 0)),
    ("async_with_for", (ACtx("ok"), None, 0)), ("async_with_for", (ACtx("swallow"), ASeq(["a"]), 0)),
    ("async_with_for", (ACtx("exit"), ASeq([]), 0)), ("async_with_for", (ACtx("ok"), ASeq([1]), "t")),
]
