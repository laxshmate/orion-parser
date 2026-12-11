/* audit8: __float128 is not supported on ARM or AArch64 (Sema, at the type specifier); the q suffix is */
int ok = sizeof(1.0Q);
struct S { int a; __float128 f; };
