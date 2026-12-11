void g(int c, ...) { __builtin_va_list ap; __builtin_va_start(ap, c); (void)__builtin_va_arg(ap, int (*)[sizeof((char[]){ { "x" } })]); __builtin_va_end(ap); }
