int f(int); int f(a) int a; { return a; } _Static_assert(__builtin_types_compatible_p(__typeof__(f), int(int)), "");
