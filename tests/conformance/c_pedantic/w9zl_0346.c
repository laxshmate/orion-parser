struct s { int w : 3; } sv; __typeof__(_Generic(1, int: sv.w)) x;
