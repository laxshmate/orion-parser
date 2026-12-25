enum e { A = 1 }; int x __attribute__((aligned(__builtin_types_compatible_p(enum e, unsigned) * 8)));
