struct s { int a; }; _Alignas(struct s __attribute__((cleanup(v)))) int k;
