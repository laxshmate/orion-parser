void f(void) { l: ; void *p[] = { (void *)sizeof(int[-1]), &&l }; }
