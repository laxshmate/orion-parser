int f(a) char a[10]; { _Static_assert(sizeof(a) == sizeof(char *), ""); return 0; }
