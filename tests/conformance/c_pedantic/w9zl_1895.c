typedef enum b { B = 8 } b, *Pb; int f(int x __attribute__((aligned(_Generic((enum b[2])8, enum b[2]: 8, default: 4)))));
