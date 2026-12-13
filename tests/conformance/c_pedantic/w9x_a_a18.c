typedef unsigned long V __attribute__((vector_size(16)));
V a; typedef unsigned long C __attribute__((vector_size(16)));
C c = a <= a;
