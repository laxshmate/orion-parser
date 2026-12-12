void g(int p __attribute__((aligned(1))), long q __attribute__((aligned(2))));
void f(int p __attribute__((aligned(1)))) { enum { A = _Alignof(p) }; _Static_assert(A == 1, "x"); }
