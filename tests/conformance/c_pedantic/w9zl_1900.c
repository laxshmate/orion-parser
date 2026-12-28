typedef enum b { B = 8 } b; int f(int x __attribute__((aligned(sizeof((enum b[2] *)0)))));
