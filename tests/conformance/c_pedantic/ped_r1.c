int f(void) { static void *t[] = { &&a }; goto *t[0]; a: return 0; }
