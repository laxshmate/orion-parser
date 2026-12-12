/* static initializers Clang evaluates (audit9 Q): addresses in integers as wide as a pointer, + / - a number,
   _Bool of an address, offsetof-like null-based member addresses; excess elements are not evaluated (GNU) */
typedef __UINTPTR_TYPE__ uintptr_t;
struct S { int a; int b; };
int g; int arr[4];
_Bool b1 = (_Bool)&g;
char c1 = (_Bool)&g;
long l1 = (long)&g + 4;
long l2 = 4 + (long)&g;
unsigned long l3 = (unsigned long)(long)&g - 4;
long l4 = (long)&((struct S *)0)->b * 2;
int i1 = (int)(long)&((struct S *)0)->b;
float f1 = (float)(long)&((struct S *)0)->b;
long l5 = !(long)&g;
long l6 = (long)&g ? 1 : 2;
char *p1 = (char *)(long)&g + 1;
long l7 = (long)(&arr[2] - &arr[0]);
int f(void) { return (int)(l1 + l2 + l3 + l4 + i1 + l5 + l6 + l7) + b1 + c1 + (int)f1 + *p1; }
