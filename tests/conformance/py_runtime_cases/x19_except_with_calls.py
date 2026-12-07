def risky():
    raise KeyError

def handle(e):
    return str(e)

def cleanup():
    return 0

def main():
    try:
        risky()
    except KeyError as e:
        r = handle(e)
    finally:
        cleanup()
    return r
