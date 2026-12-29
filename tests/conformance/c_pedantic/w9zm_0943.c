struct s { int m; } sv; float fl; int y; void h(__builtin_va_list v) { __builtin_va_arg(v, union s [fl]); }
