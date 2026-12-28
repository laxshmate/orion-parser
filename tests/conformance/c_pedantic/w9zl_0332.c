struct s { int w : 3; } sv; int f(__typeof__(sv.w) x) { return 0; }
