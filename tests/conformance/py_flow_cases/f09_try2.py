"""try (2): except*, raise ... from, bare raise, nested finally, return / break / continue in finally, exceptions in
else / finally / handlers, ``except ... as e``."""
from _helpers import X, After, Oops, sink, one, key_error, index_error


def star_groups(excs, kinds, caught, first=ValueError):
    try:
        raise ExceptionGroup("g", excs)
    except* first as eg:
        caught.append(len(eg.exceptions))
    except* kinds:
        caught.append("k")
    return caught


def star_after(f, caught):
    try:
        f()
    except* KeyError:
        caught.append("key")
    else:
        caught.append("none")
    return caught


def raise_from(x, msg):
    try:
        y = 10 // x
    except ZeroDivisionError as e:
        raise ValueError(msg) from e
    return y


def bare_reraise(x, log):
    try:
        y = 10 // x
    except ZeroDivisionError:
        log.append("zde")
        raise
    return y


def nested_finally(x, log):
    try:
        try:
            y = 10 // x
        finally:
            log.append("inner")
    finally:
        log.append("outer")
    return y


def return_overrides(x, r):
    try:
        y = 10 // x
        return y
    finally:
        if r:
            return r


def break_in_finally(xs, out):
    for x in xs:
        try:
            out.append(10 // x)
        finally:
            if x == 2:
                break
    return out


def continue_in_finally(xs, out):
    for x in xs:
        try:
            out.append(10 // x)
        finally:
            if x == 2:
                continue
        out.append(x)
    return out


def exc_in_else(x, f):
    try:
        y = 10 // x
    except ZeroDivisionError:
        y = 0
    else:
        y = f(y)
    return y


def exc_in_handler(x, f):
    try:
        y = 10 // x
    except ZeroDivisionError:
        y = f(x)
    return y


def as_name_deleted(x, d):
    e = d
    try:
        y = 10 // x
    except ZeroDivisionError as e:
        y = str(e) + d
    return y, d


def handler_chain(x, a, b, c):
    try:
        y = [1][x]
    except a:
        y = "a"
    except b:
        y = "b"
    except c:
        y = "other"
    return y


def try_in_loop_else(xs, d, out):
    for x in xs:
        try:
            v = d // x
        except ZeroDivisionError:
            break
        else:
            out.append(v)
    else:
        out.append("all")
    return out


def finally_after_return_value(x, log):
    try:
        return 10 // x
    finally:
        log.append(x)


CALLS = [
    ("star_groups", ([ValueError(1)], TypeError, [])), ("star_groups", ([TypeError(1)], TypeError, [])),
    ("star_groups", ([ValueError(1), TypeError(2)], TypeError, [])), ("star_groups", ([KeyError(1)], TypeError, [])),
    ("star_groups", ([], TypeError, [])), ("star_groups", ([ValueError(1)], TypeError, None)),
    ("star_groups", ([TypeError(1)], TypeError, None)), ("star_groups", ([TypeError(1)], 1, [])),
    ("star_groups", ([ValueError(1)], TypeError, X(append=After(0, sink)))),
    ("star_groups", ([ValueError(1)], TypeError, [], 1)),
    ("star_after", (one, [])), ("star_after", (key_error, [])), ("star_after", (index_error, [])),
    ("star_after", (key_error, None)), ("star_after", (one, None)), ("star_after", (None, [])),
    ("raise_from", (2, "m")), ("raise_from", (0, "m")), ("raise_from", ("a", "m")),
    ("bare_reraise", (2, [])), ("bare_reraise", (0, [])), ("bare_reraise", ("a", [])), ("bare_reraise", (0, None)),
    ("nested_finally", (2, [])), ("nested_finally", (0, [])), ("nested_finally", (2, None)),
    ("nested_finally", (2, X(append=After(1, sink)))),
    ("return_overrides", (2, 0)), ("return_overrides", (2, 7)), ("return_overrides", (0, 7)),
    ("return_overrides", (0, 0)), ("return_overrides", (2, X())), ("return_overrides", (0, X())),
    ("break_in_finally", ([1, 2, 5], [])), ("break_in_finally", ([1], [])), ("break_in_finally", ([0, 2], [])),
    ("break_in_finally", (None, [])), ("break_in_finally", ([X(rfloordiv=1)], [])), ("break_in_finally", ([0], [])),
    ("continue_in_finally", ([1, 2, 5], [])), ("continue_in_finally", ([0, 2], [])),
    ("continue_in_finally", (None, [])), ("continue_in_finally", ([X(rfloordiv=1)], [])),
    ("continue_in_finally", ([0], [])), ("continue_in_finally", ([5], X(append=After(1, sink)))),
    ("continue_in_finally", ([1, 5], [])),
    ("exc_in_else", (2, str)), ("exc_in_else", (0, str)), ("exc_in_else", (2, None)), ("exc_in_else", ("a", str)),
    ("exc_in_handler", (2, str)), ("exc_in_handler", (0, str)), ("exc_in_handler", (0, None)),
    ("exc_in_handler", ("a", str)),
    ("as_name_deleted", (2, "5")), ("as_name_deleted", (0, "5")), ("as_name_deleted", ("a", "5")),
    ("as_name_deleted", (0, None)),
    ("handler_chain", (0, IndexError, TypeError, Exception)), ("handler_chain", (5, IndexError, TypeError, Exception)),
    ("handler_chain", ("a", IndexError, TypeError, Exception)),
    ("handler_chain", (X(index=Oops), IndexError, TypeError, Exception)),
    ("handler_chain", (5, 1, TypeError, Exception)), ("handler_chain", ("a", KeyError, 1, Exception)),
    ("handler_chain", (X(index=Oops), IndexError, TypeError, 1)),
    ("handler_chain", (X(index=Oops), IndexError, TypeError, KeyError)),
    ("try_in_loop_else", ([1, 2], 10, [])), ("try_in_loop_else", ([1, 0], 10, [])), ("try_in_loop_else", ([], 10, [])),
    ("try_in_loop_else", (None, 10, [])), ("try_in_loop_else", (["a"], 10, [])), ("try_in_loop_else", ([1], 10, [])),
    ("try_in_loop_else", ([1], 10, None)), ("try_in_loop_else", ([], 10, None)),
    ("finally_after_return_value", (2, [])), ("finally_after_return_value", (0, [])),
    ("finally_after_return_value", (2, None)), ("finally_after_return_value", (0, None)),
]
