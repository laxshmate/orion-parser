typedef __UINTPTR_TYPE__ uintptr_t;
int g; int arr[4]; struct S { int a; int b; } s; void fn(void);
long v[2][1] = { { 1 }, { (long)&g ? (long)&g & 1 : 0 } };
