struct s { int w : 3; } sv; __typeof__(1 ? sv.w : sv.w) x;
