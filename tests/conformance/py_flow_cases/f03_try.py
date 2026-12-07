"""try / except / else / finally with return, break, continue, raise inside."""
from _helpers import X, After, Oops, sink


def try_except(x):
    try:
        y = 10 // x
    except ZeroDivisionError:
        y = -1
    return y


def try_else_finally(x, log):
    try:
        y = 10 // x
    except ZeroDivisionError:
        log.append("zde")
        y = 0
    else:
        log.append("ok")
    finally:
        log.append("fin")
    return y, log


def finally_return(x, z):
    try:
        if x:
            return "try"
        y = x - 1
    finally:
        w = z * 2
    return y + w


def return_in_finally(x):
    try:
        y = 1 / x
    finally:
        return "fin"


def loop_try_continue(xs, out):
    for x in xs:
        try:
            v = 10 // x
        except ZeroDivisionError:
            continue
        finally:
            out.append("f")
        out.append(v)
    return out


def loop_try_break(xs, n):
    for x in xs:
        try:
            if x < 0:
                break
            n += x
        finally:
            n += 100
    return n


def nested_try(a, b, r, vtype):
    try:
        try:
            r.append(10 // a)
        except ZeroDivisionError:
            r.append("a0")
            raise ValueError("re")
        r.append(10 // b)
    except vtype:
        r.append("val")
    except ZeroDivisionError:
        r.append("b0")
    return r


def raise_caught(x):
    try:
        if x < 0:
            raise ValueError("neg")
        y = x
    except ValueError as e:
        y = len(str(e)) + x
    return y


def raise_uncaught(x):
    if x < 0:
        raise ValueError(x)
    y = x + 1
    return y


def reraise(x, suffix):
    try:
        try:
            y = 1 / x
        except ZeroDivisionError as e:
            raise RuntimeError("wrapped") from e
    except RuntimeError as r:
        y = str(r) + suffix
    return y


def bare_except(x):
    try:
        y = int(x)
    except:
        y = None
    return y


def multi_except(x, kinds, other, tag):
    try:
        y = [1, 2][x]
    except kinds as e:
        y = type(e).__name__ + tag
    except other:
        y = "other"
    return y


def finally_raise(x, r):
    try:
        r.append(x)
        if x:
            raise KeyError(x)
    finally:
        r.append("done")
    return r


def try_else_return(x):
    try:
        y = x + 0
    except ValueError:
        return -1
    else:
        return y * 2
    finally:
        pass


CALLS = [
    ("try_except", (2,)), ("try_except", (0,)), ("try_except", ("a",)),
    ("try_else_finally", (5, [])), ("try_else_finally", (0, [])), ("try_else_finally", ("a", [])),
    ("try_else_finally", (0, None)), ("try_else_finally", (5, None)),
    ("try_else_finally", (5, X(append=After(1, sink)))),
    ("finally_return", (1, 2)), ("finally_return", (0, 2)), ("finally_return", (X(), 2)),
    ("finally_return", (0, None)), ("finally_return", (X(bool=False), 2)),
    ("finally_return", (X(bool=False, sub="s"), 2)), ("finally_return", (1, None)),
    ("return_in_finally", (1,)), ("return_in_finally", (0,)),
    ("loop_try_continue", ([1, 0, 2], [])), ("loop_try_continue", ([1, "a"], [])), ("loop_try_continue", ([], [])),
    ("loop_try_continue", (None, [])), ("loop_try_continue", ([1], X(append=After(1, sink)))),
    ("loop_try_continue", ([0], None)),
    ("loop_try_break", ([1, 2], 0)), ("loop_try_break", (["a"], 0)), ("loop_try_break", ([1, -1, 5], 0)),
    ("loop_try_break", ([], 0)), ("loop_try_break", (None, 0)), ("loop_try_break", ([1], "n")),
    ("loop_try_break", ([-1], "n")),
    ("nested_try", (1, 1, [], ValueError)), ("nested_try", (1, "a", [], ValueError)),
    ("nested_try", ("a", 1, [], ValueError)), ("nested_try", (0, 1, [], ValueError)),
    ("nested_try", (1, 0, [], ValueError)), ("nested_try", (1, 1, None, ValueError)),
    ("nested_try", (0, 1, X(append=After(1, sink)), ValueError)),
    ("nested_try", (1, 1, X(append=After(1, sink)), ValueError)),
    ("nested_try", (1, "a", X(append=After(1, sink)), ValueError)),
    ("nested_try", (1, 0, X(append=After(2, sink)), ValueError)),
    ("nested_try", (0, 1, X(append=After(2, sink)), ValueError)), ("nested_try", (0, 1, [], 1)),
    ("raise_caught", (-1,)), ("raise_caught", ("a",)), ("raise_caught", (4,)), ("raise_caught", (X(lt=True),)),
    ("raise_uncaught", (-1,)), ("raise_uncaught", (4,)), ("raise_uncaught", ("a",)),
    ("raise_uncaught", (X(lt=False),)),
    ("reraise", (0, "!")), ("reraise", ("a", "!")), ("reraise", (4, "!")), ("reraise", (X(rtruediv=1), "!")),
    ("reraise", (0, None)),
    ("bare_except", ("12",)), ("bare_except", ("zz",)),
    ("multi_except", (0, IndexError, Exception, "")), ("multi_except", ("a", (IndexError, TypeError), Exception, "")),
    ("multi_except", (9, (IndexError, TypeError), Exception, "")), ("multi_except", (9, ValueError, Exception, "")),
    ("multi_except", (9, 1, Exception, "")), ("multi_except", (X(index=X()), Oops, Exception, "")),
    ("multi_except", (9, IndexError, Exception, None)), ("multi_except", (9, ValueError, 1, "")),
    ("finally_raise", (0, [])), ("finally_raise", (3, [])), ("finally_raise", (0, None)),
    ("finally_raise", (X(), [])), ("finally_raise", (0, X(append=After(1, sink)))),
    ("finally_raise", (3, X(append=After(1, sink)))),
    ("try_else_return", (4,)), ("try_else_return", (X(add=ValueError),)), ("try_else_return", ("x",)),
    ("try_else_return", (X(add=X()),)),
]
