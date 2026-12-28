enum b { B = 8 }; int x __attribute__((aligned(_Generic("struct b", char *: 8))));
