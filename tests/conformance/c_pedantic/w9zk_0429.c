enum e { A = 8 }; int x __attribute__((aligned(sizeof(__typeof__(enum e)))));
