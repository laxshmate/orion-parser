struct q { int a; } *qp; void h(int n) { L: __attribute__((vector_size())) int x[*qp]; }
