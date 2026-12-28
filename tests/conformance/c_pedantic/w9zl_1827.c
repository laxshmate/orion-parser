typedef int t; int f(void) { enum t *p; int x __attribute__((assume_aligned(_Generic("enum t { A }", char *: 8)))); return 0; }
