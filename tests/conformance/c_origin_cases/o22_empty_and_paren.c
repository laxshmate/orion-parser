int f(int); int g(int); int h(int, int); void v(void);
#define EMPTY
#define LP (
#define CALL_LP f LP
#define NOTHING(x)
int t(int a) {
    int r = f EMPTY (a);
    NOTHING(f(a));
    r += CALL_LP a);
    return r EMPTY + g(r);
}
