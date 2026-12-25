#define AL __attribute__((aligned(sizeof(enum e))))
enum e { A = 8 }; int x AL;
