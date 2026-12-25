/* calls as written (spec §6.1, §12.8), for the lists and the call tree: in types declared inside a function, in
   operands that are not evaluated, in initializers clang drops, and through expressions that name one function */
int f(int x) { return x; }
int g(int x) { return x; }
int local_types(void) {
    enum { A = sizeof(f(1)) };
    struct S { char pad[sizeof(g(2))]; } s;
    __typeof__(f(3)) t = 0;
    return A + (int)sizeof s + t;
}
int dropped(void) {
    int twice[1] = { [0] = f(1), [0] = g(2) };
    _Alignas(sizeof(f(3))) int z = 0;
    return twice[0] + z;
}
int star(int x) { return (*f)(x) + (&g)(x); }
int generic(int x) { return _Generic(x, int: f, default: g)(x); }
int comma(int x) { return (0, g)(x); }
int choose(int x) { return __builtin_choose_expr(1, f, g)(x); }
