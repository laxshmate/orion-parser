struct s { int w : 3; } sv; int f(x) __typeof__(sv.w) x; { return 0; }
