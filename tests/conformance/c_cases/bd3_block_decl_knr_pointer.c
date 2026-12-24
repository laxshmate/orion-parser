/* an old-style (K&R) block declaration, a function pointer taken and called, a statement expression */
int g(int v) { return v; }
void use(void) {
    int old();
    int (*fp)(int) = g;
    old(1);
    fp(2);
    (void)({ extern int later(int); 0; });
}
int old(v) int v; { return g(v); }
int later(int v) { return old(v); }
void init(void) {
    extern int (*table)(int);
    table = later;
}
int (*table)(int) = g;
