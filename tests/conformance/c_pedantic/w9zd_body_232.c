typedef int T0; void f(int n) { if (n) [[maybe_unused]] int x; } int x; void g(void) { x = 1; }
