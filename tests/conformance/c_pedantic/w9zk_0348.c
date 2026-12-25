struct s { int a; }; int k = sizeof(__attribute__((vector_size(0))) struct s *[2] __attribute__((weak(1))));
