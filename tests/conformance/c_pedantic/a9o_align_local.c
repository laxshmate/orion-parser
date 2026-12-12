void f(void) { int l1 __attribute__((aligned(1))); long l2 [[gnu::aligned(2)]]; static char l3 __attribute__((aligned(4)));
 enum { A = _Alignof(l1), B = _Alignof(l2), C = _Alignof(l3) }; }
