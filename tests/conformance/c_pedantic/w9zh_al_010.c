struct s { char a; double d; }; int b __attribute__((aligned(__builtin_offsetof(struct s, d))));
