struct s { int m; } *sp; __builtin_va_list ap; char *cp; void h(_Alignas(_Generic(1, int: 'c')) int b[*sp][0]);
