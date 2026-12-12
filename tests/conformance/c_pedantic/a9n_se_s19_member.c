void f(void) { enum { H = sizeof ({ struct P { char a; long b; } p; p.b; }) }; _Static_assert(H == 1, "h"); }
