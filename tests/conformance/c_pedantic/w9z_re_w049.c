int f(const char *fmt, ...); int f(fmt) const char *fmt; { __builtin_va_list ap; __builtin_va_start(ap, fmt); return 0; }
