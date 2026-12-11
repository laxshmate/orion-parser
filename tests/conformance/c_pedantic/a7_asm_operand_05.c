void f(void){ int x; __asm__("" : "=r"(_Generic(0, int: 1, default: x))); }
