/* __arithmetic_fence: the result has the type of its argument (audit9 P; clang x86-64 / AArch64) */
float g(float f) { return __arithmetic_fence(f); }
double h(double d) { return __arithmetic_fence(d) * 2.0 + __arithmetic_fence(d - 1); }
long double k(long double v) { __typeof__(__arithmetic_fence(v)) w = v; return w; }
_Complex float c(_Complex float z) { return __arithmetic_fence(z); }
