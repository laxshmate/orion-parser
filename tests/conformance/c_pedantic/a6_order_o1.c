#define LOG(fmt, ...) printf(fmt, __VA_ARGS__)
int printf(const char *, ...);
void f(void) { LOG("x"); }
