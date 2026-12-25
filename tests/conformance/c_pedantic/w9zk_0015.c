enum e { A = 8 }; int x __attribute__((aligned(_Generic((enum e)1, enum e: 8, default: 3))));
