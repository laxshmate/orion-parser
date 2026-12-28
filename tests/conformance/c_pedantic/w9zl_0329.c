struct s { int w : 3; } sv; int k = sizeof(__typeof__(sv.w));
