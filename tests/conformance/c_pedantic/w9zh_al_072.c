enum __attribute__((aligned(8))) z { A }; struct w { char c; enum z e; }; int k[sizeof(struct w) == 16 ? 1 : -1];
