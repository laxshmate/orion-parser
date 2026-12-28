enum b { B = 8 } b; struct { int j; } __attribute__((aligned(sizeof((enum b[2] *)0)))) x;
