typedef __UINTPTR_TYPE__ uintptr_t;
int g; int arr[4]; struct S { int a; int b; } s; void fn(void);
void f(void) { static long v = (long)&g & 1; }
