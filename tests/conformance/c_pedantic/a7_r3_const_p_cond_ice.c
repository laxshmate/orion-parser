int x;
enum { Q1 = __builtin_constant_p(x) ? x : 3 };
