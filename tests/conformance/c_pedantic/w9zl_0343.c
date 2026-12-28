struct s { int w : 3; } sv; _Atomic(__typeof__(sv.w)) x;
