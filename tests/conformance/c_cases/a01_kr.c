int add(a, b)
    int a;
    int b;
{
    return a + b;
}

int apply(fn, x)
    int (*fn)(int);
    int x;
{
    return fn(x) + add(x, 1);
}

int twice(f, x)
    int f(int);   /* parameter of function type, adjusted to pointer */
    int x;
{
    return f(f(x));
}

static int inc(int v) { return v + 1; }

int kr_main(void)
{
    return apply(inc, 2) + twice(inc, 3) + add(1, 2);
}
