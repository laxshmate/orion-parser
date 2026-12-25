enum e { A = 8 }; _Alignas(sizeof(enum e)) int x __attribute__((aligned(_Alignof(enum e))));
