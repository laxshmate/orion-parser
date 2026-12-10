int f(const char *p){ return __builtin_strlen(p) + __builtin_ffs(3) + __builtin_popcountl(7UL); }
