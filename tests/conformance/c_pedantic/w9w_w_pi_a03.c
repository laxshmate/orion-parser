#pragma clang diagnostic error "-Wpointer-to-int-cast"
int g; char *p; long f(void) { return (short)p; }
