void h(int n) { L: __attribute__((aligned(16))) int x; _Static_assert(_Alignof(x) == 4, ""); }
