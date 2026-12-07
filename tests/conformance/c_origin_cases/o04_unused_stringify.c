int f(int); int g(int); int h(int, int); void v(void);
#define IGNORE(x) 0
#define STR(x) #x
#define BOTH(x) (STR(x), x)
int puts(const char *);
int t(int a) {
    int r = IGNORE(f(a));
    puts(STR(f(a)));
    r = (BOTH(g(a)), 1);
    return r;
}
