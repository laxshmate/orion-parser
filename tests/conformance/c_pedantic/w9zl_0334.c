struct s { int w : 3; } sv; struct z { __typeof__(sv.w) x; };
