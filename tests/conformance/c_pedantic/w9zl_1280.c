void a(void); int x __attribute__((aligned(_Generic((a) 8, int: 8))));
