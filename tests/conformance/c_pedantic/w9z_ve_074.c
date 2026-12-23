typedef int E __attribute__((ext_vector_type(4)));struct s { E e; } s; enum { X = 1 + (s.e).x };
