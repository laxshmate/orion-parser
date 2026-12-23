typedef int (*CB)(int); void f(CB, const char *); void f(c, s) CB c; char *s; { c(1); }
