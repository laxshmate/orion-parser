int f(int); int g(int); int h(int, int); void v(void);
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define CAST(T, e) ((T)(e))
int t(int a, int b) {
    long r = CAST(long, MAX(f(a), g(b)));
    return (int)r + MAX(1, MAX(2, f(3)));
}
