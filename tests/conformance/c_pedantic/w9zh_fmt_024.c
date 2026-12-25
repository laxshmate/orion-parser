int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) {
#pragma clang diagnostic ignored "-Wpedantic"
printf("%p"
,p
#pragma clang diagnostic error "-Wpedantic"
); }
