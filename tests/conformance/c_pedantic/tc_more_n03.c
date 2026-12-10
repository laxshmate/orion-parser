struct S { int a; }; _Atomic struct S s; void f(void){ s.a = 1; }
