int r7 [[gnu::aligned(1)]]; long r8 __attribute__((aligned(2))) __attribute__((aligned(1)));
enum { A = _Alignof(r7), B = _Alignof(r8), C = __alignof__(r7), D = __alignof__(r8) };
