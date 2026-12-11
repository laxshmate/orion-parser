void g(int c, ...) { __builtin_va_list ap; __builtin_va_start(ap, c); (void)__builtin_va_arg(ap, int (*)[1 ? (void)0 : 1]); __builtin_va_end(ap); }
