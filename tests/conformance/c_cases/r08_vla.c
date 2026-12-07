int f(void); int g(int);
void v1(int n) { int a[n][f()]; (void)a; }
void v2(int n) { typedef int T[f()]; T x; (void)x; }
void v3(int n, int a[n]) { (void)a; }
void v4(int n, int a[static f()]) { (void)a; }
void v5(void) { unsigned long s = sizeof(int[f()]); (void)s; }
void v6(void *p) { int (*q)[f()] = (int(*)[g(1)])p; (void)q; }
void v7(void) { struct B { int x : sizeof(f()); } b = {0}; enum { E = sizeof(g(1)) }; (void)b; }
void v8(void) { _Static_assert(sizeof(f()) == sizeof(int), "x"); }
void v9(void) { _Alignas(sizeof(f())) int z = 0; (void)z; }
void v12(void) { unsigned long s = sizeof(int(*)[f()]); (void)s; }
void v13(int n) { unsigned long s = sizeof(int[n][f()]); (void)s; }
void v14(int n) { unsigned long s = sizeof(const int[f()]); (void)s; }
void v15(int n) { int (*p)[n] = 0; unsigned long s = sizeof(*p) + sizeof(int[n]); (void)s; }
void v16(int n) { int a[n]; int b[g(n)]; (void)a; (void)b; }
_Static_assert(sizeof(int) == 4, "file");
struct W { int a; _Static_assert(sizeof(int) == 4, "member"); int b : sizeof(char) + 1; };
enum { EX = sizeof(int) * 2 };
