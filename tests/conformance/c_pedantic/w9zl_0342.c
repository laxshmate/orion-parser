struct s { int w : 3; } sv; int x __attribute__((aligned(sizeof(__typeof__(sv.w)))));
