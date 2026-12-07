// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
    switch (x) {
    case 1:
#ifdef A
    case 2:
#endif
        x = f(x);
        break;
#ifdef B
    case 3:
        x = g(x);
        break;
#endif
    default:
        x = 0;
    }
    return x;
}
