int f(const int (*)(void)); int f(a) int (*a)(void); { return a(); }
