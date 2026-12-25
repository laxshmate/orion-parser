struct q { int a; } *qp; void h(int n) { L: __attribute__((regparm(9))) int x[*qp]; }
