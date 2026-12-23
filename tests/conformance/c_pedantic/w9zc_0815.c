int f(const int (*)[2]); int f(); int f(a) volatile int (*a)[2]; { return 0; }
