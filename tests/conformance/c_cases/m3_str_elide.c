int f(void), g(void), h(void);
void t(void) { struct { char s[4]; int x; } a[2] = {"abc", f(), "def", g(), h()}; }
