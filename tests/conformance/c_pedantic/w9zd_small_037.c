int snprintf(char *, __SIZE_TYPE__, const char *, ...); void f(int *p) { snprintf(0, 0, "%p", p); }
