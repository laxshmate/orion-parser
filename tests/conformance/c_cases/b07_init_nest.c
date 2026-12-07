int f(void), g(void), h(void), k(void), m(void);
void t1(void) { int a[2][2] = {f(), g(), h(), k(), m()}; }
void t2(void) { struct { int a[2]; int b; } s = {f(), g(), h(), k()}; }
void t3(void) { union { int a; int b; } u = {f(), g()}; }
void t4(void) { int x = {f(), g()}; }
void t5(void) { int a[2][2] = {1, {f(), g()}, 3}; }
void t6(void) { struct { char s[4]; int x; } a[2] = {"abc", f(), "def", g(), h()}; }
void t7(void) { struct { char *p; int a[2]; } s[2] = {"x", 1, f(), "y", g(), h()}; }
void t8(void) { char s[2][3] = {"ab", "cd", f()}; }
