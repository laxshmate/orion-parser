int (*pa)[10];
typeof(*pa) t1; typeof(pa[0]) t2; __typeof__(*pa) *t3;
enum { K1 = sizeof t1, K2 = sizeof t2, K3 = sizeof *t3, K4 = sizeof (typeof(*pa)), K5 = sizeof(__typeof__(**&pa)) };
