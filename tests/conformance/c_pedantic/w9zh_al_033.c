enum __attribute__((aligned(8))) z { A }; struct w { char c; enum z e : 3; }; int k[sizeof(struct w) == 8 ? 1 : -1];
