int f(int x) { __asm__ goto("" : : "r"(x) : "memory" : L, M); return 0; L: return 1; M: return 2; }
