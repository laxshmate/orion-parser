enum u { U0 = 4 }; struct t { enum u e; }; typedef int x __attribute__((vector_size(sizeof(__attribute__((unused)) enum t))));
