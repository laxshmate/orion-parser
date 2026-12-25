#define E enum e
E { A = 8 }; int x __attribute__((aligned(sizeof(E))));
