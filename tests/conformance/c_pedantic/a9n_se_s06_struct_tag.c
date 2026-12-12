void f(void) { enum { H = sizeof ({ struct S { char c[7]; } s; s; }) }; _Static_assert(H == 8, "h"); }
