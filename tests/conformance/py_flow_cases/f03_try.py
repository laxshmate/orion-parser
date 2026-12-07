"""try / except / else / finally with return, break, continue, raise inside."""


def try_except(x):
    try:
        y = 10 // x
    except ZeroDivisionError:
        y = -1
    return y


def try_else_finally(x):
    log = []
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


def finally_return(x):
    try:
        if x:
            return "try"
        y = 1
    finally:
        z = 2
    return y + z


def return_in_finally(x):
    try:
        y = 1 / x
    finally:
        return "fin"


def loop_try_continue(xs):
    out = []
    for x in xs:
        try:
            v = 10 // x
        except ZeroDivisionError:
            continue
        finally:
            out.append("f")
        out.append(v)
    return out


def loop_try_break(xs):
    n = 0
    for x in xs:
        try:
            if x < 0:
                break
            n += x
        finally:
            n += 100
    return n


def nested_try(a, b):
    r = []
    try:
        try:
            r.append(10 // a)
        except ZeroDivisionError:
            r.append("a0")
            raise ValueError("re")
        r.append(10 // b)
    except ValueError:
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
        y = len(str(e))
    return y


def raise_uncaught(x):
    if x < 0:
        raise ValueError(x)
    y = x + 1
    return y


def reraise(x):
    try:
        try:
            y = 1 / x
        except ZeroDivisionError as e:
            raise RuntimeError("wrapped") from e
    except RuntimeError as r:
        y = str(r)
    return y


def bare_except(x):
    try:
        y = int(x)
    except:
        y = None
    return y


def multi_except(x):
    try:
        y = [1, 2][x]
    except (IndexError, TypeError) as e:
        y = type(e).__name__
    except Exception:
        y = "other"
    return y


def finally_raise(x):
    r = []
    try:
        r.append(x)
        if x:
            raise KeyError(x)
    finally:
        r.append("done")
    return r


def try_else_return(x):
    try:
        y = int(x)
    except ValueError:
        return -1
    else:
        return y * 2
    finally:
        pass


CALLS = [
    ("try_except", (2,)), ("try_except", (0,)), ("try_except", ("a",)),
    ("try_else_finally", (5,)), ("try_else_finally", (0,)), ("try_else_finally", ("a",)),
    ("finally_return", (1,)), ("finally_return", (0,)),
    ("return_in_finally", (1,)), ("return_in_finally", (0,)),
    ("loop_try_continue", ([1, 0, 2],)), ("loop_try_continue", ([1, "a"],)), ("loop_try_continue", ([],)),
    ("loop_try_break", ([1, 2],)), ("loop_try_break", (["a"],)), ("loop_try_break", ([1, -1, 5],)), ("loop_try_break", ([],)),
    ("nested_try", (1, 1)), ("nested_try", (1, "a")), ("nested_try", ("a", 1)), ("nested_try", (0, 1)), ("nested_try", (1, 0)),
    ("raise_caught", (-1,)), ("raise_caught", ("a",)), ("raise_caught", (4,)),
    ("raise_uncaught", (-1,)), ("raise_uncaught", (4,)),
    ("reraise", (0,)), ("reraise", ("a",)), ("reraise", (4,)),
    ("bare_except", ("12",)), ("bare_except", ("zz",)),
    ("multi_except", (0,)), ("multi_except", ("a", )), ("multi_except", (9,)), ("multi_except", ("a",)), ("multi_except", (None,)),
    ("finally_raise", (0,)), ("finally_raise", (3,)),
    ("try_else_return", ("4",)), ("try_else_return", (None,)), ("try_else_return", ("x",)),
]
