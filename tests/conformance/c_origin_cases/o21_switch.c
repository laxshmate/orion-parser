int f(int); int g(int); int h(int, int); void v(void);
#define CASE(n) case n: return f(n);
#define DEFAULT default: return g(0);
int t(int a) {
    switch (a) {
    CASE(1)
    CASE(2)
    DEFAULT
    }
}
