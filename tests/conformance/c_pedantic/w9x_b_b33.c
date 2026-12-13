#pragma clang diagnostic error "-Wbitfield-constant-conversion"
struct S { int b : 2; unsigned u : 2; _Bool k : 1; int one : 1; unsigned uone : 1; long long w : 40; enum E { A, B } e : 1; signed char c : 3; } s;
void f(void) { struct S t = (struct S){ 8 }; (void)t; }
