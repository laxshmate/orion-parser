typedef __UINTPTR_TYPE__ uintptr_t;
int g; int arr[4]; struct S { int a; int b; } s; void fn(void);
struct T { long x; float y; } v = { (long)&g, (float)(long)&g };
