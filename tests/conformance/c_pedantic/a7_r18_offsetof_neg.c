struct S { int a[3]; };
int o = __builtin_offsetof(struct S, a[-1]);
