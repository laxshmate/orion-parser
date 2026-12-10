struct S { int a; }; _Atomic struct S s; int f(void){ return s.a; }
