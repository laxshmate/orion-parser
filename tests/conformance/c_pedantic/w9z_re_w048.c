extern int errno_; int f(const char *fmt, ...); int f(fmt) char *fmt; { __builtin_va_list ap; __builtin_va_start(ap, fmt); return 0; }
