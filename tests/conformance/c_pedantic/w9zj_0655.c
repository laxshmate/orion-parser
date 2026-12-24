void f(void) { _Alignas(16) char b[] = "abc"; _Alignas(1) char c[] = "a"; static _Alignas(16) int d[] = { 1, 2 }; }
