struct s { int a; }; enum __attribute__((vector_size(1,2), aligned(08))) s x __attribute__((aligned(8))) 5;
