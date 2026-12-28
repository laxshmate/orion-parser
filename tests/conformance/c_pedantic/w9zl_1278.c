void a(void); union a { int m; long k; }; int f(int x __attribute__((aligned(_Generic((a)8, a: 8, default: 4)))));
