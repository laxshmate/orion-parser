enum __attribute__((aligned(2))) z { A }; int k[__alignof__(enum z) == 2 ? 1 : -1];
