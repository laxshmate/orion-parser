struct s { int m; long l; int w : 3; }; union uu { int a; }; enum e { E0, E1 = 8 }; typedef int T; extern int g[]; int y; int *ip; struct s sv; struct q; struct q *qp; void vf(void);
#define AL(n) __attribute__((aligned(n)))
int x[-1] AL("a" 3);
