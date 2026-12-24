int printf(const char *, ...); char *ngettext(const char *, const char *, int) __attribute__((format_arg(1))) __attribute__((format_arg(2))); void f(int *p) { printf(ngettext("%d", "%p", 1), p); }
