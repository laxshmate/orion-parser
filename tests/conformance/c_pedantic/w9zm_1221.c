struct s { int m; } *sp; __builtin_va_list ap; char *cp; void h(_Alignas(8) int b[__builtin_va_arg(ap, struct s)][0]);
