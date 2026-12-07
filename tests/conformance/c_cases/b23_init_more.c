int f(void), g(void), h(void), k(void);
struct P { int x, y; };
void t1(void) { int a[2][2] = {{f()}, g(), h(), k()}; }
void t2(void) { struct { int a; int b[2]; } s = {f(), {g(), h(), k()}}; }
void t3(void) { struct P ps[2] = {f(), {g(), h()}}; }
void t4(void) { int *p = (int[2]){f(), g(), h()}; }
void t5(void) { struct { int a; int : 3; int b; } s = {f(), g(), h()}; }
void t6(void) { struct { int a; union { int b; int c; }; } s = {f(), g(), h()}; }
void t7(void) { struct { int a; struct { int b, c; }; } s = {f(), g(), h(), k()}; }
void t8(void) { struct P ps[2] = {{f(), g()}, h(), k()}; }
