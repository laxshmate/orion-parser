__extension__ int f(int a) { return __builtin_types_compatible_p(int, int) + ({ int b = a; b; }); } int g(void) { return ({ 1; }); }
