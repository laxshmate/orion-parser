enum e { A = 8 }; int x __attribute__((aligned(__builtin_types_compatible_p(enum e, enum e) * 4)));
