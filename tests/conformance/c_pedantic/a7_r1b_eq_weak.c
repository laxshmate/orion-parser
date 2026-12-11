extern int w __attribute__((weak));
int g;
enum { X = &w == &g };
