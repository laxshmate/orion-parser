int snprintf(char *, __SIZE_TYPE__, const char *, ...); void f(int *p) { char b[9]; snprintf(b, 9, "%p", p); }
