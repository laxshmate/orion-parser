// MACROS: A B C
int f(int); int g(int); int h(int); void v(void);
struct S {
    int a;
#ifdef A
    int b;
#endif
};
enum E {
    E1,
#ifdef B
    E2,
#endif
    E3
};
int tab[] = {
    1,
#ifdef C
    2,
#endif
    3
};
int t(void) { return f(tab[0]) + E3; }
