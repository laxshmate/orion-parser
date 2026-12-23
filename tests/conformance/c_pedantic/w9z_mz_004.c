int
f(a, b)
    int a;
    __attribute__((aligned(3))) int b;
{ return a; }
