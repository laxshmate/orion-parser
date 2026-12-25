enum e { A = 8 }; struct t { enum e b; char c[8]; }; int x __attribute__((aligned(__builtin_offsetof(struct t, b) + 8)));
