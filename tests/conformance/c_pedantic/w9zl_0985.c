struct s { int a; }; void h(__builtin_va_list v) { __builtin_va_arg(v, struct s).a; }
