int f(int);
int sa(void)
{
    _Static_assert(sizeof(f(1)) == sizeof(int), "size");
    enum { E = sizeof(f(2)) };
    struct B { int b : sizeof(f(3)); } bb = { 0 };
    return E + bb.b;
}
