union t { int c; long d; }; int x __attribute__((alloc_align(_Generic((enum t *)0, enum t *: 8, default: 4))));
