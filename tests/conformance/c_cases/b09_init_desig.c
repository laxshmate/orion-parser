int f(void), g(void), h(void), k(void);
struct in { int a; int b; };
struct out { struct in a[2]; int z; };
void t1(void) { struct out o = { .a[1].b = f(), g(), h() }; }
void t2(void) { int a[2] = {f(), g(), [0] = h()}; }
void t3(void) { union { int a; int b; } u = {.b = f(), g()}; }
void t4(void) { struct in ps[2] = { [1].b = f(), g() }; }
void t5(void) { struct in ps[2] = { [1] = {f(), g(), h()} }; }
void t6(void) { union { struct { int a, b; } s; int c; } u = {f(), g(), h()}; }
void t7(void) { struct out o = { .z = f(), g() }; }
void t8(void) { struct out o = { {{f(), g()}, {h()}}, k() }; }
