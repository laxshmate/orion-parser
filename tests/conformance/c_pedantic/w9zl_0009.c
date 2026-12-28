typedef enum e { A = 8 } e; int x __attribute__((aligned(sizeof(enum e))));
