int r;
enum { V1 = __builtin_add_overflow(1, 2, &r) };
