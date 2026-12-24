int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) { char b[9]; sprintf(b, "%p", p); snprintf(b, 9, "%p", p); fprintf(stdout, "%p", p); }
