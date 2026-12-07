int f(void), g(void), h(void);
void t(void) { struct { char *p; int a[2]; } s[2] = {"x", 1, f(), "y", g(), h()}; }
