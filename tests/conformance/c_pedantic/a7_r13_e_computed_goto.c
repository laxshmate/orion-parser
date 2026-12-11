void f(void) { l: ; void *p = &&l; goto *(p + sizeof(int[-1])); }
