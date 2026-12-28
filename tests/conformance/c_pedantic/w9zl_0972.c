void h(int y, ...) { __builtin_va_list v; __builtin_va_start(v, y); __builtin_va_arg(v, int); __builtin_va_arg(v, double); __builtin_va_end(v); }
