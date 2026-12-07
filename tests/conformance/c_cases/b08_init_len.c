int f(void), g(void), h(void), k(void);
enum { N = 2 };
#define M 2
struct fam2 { int n; int m; int d[]; };
void t1(void) { int a[N] = {f(), g(), h()}; }
void t2(void) { int b[M] = {f(), g(), h()}; }
void t3(void) { int c[sizeof(int) / 2] = {f(), g(), h()}; }
void t4(void) { struct fam2 v = {f(), g()}; }
void t5(void) { int a[4] = {[2] = f(), g(), h()}; }
void t6(void) { int a[(N)] = {f(), g(), h()}; }
void t7(void) { int a[N + 1] = {f(), g(), h(), k()}; }
typedef int A2[2];
void t8(void) { A2 x = {f(), g(), h()}; }
void t9(void) { int a[2] = {f(), g()}; struct { A2 q; int r; } s = {f(), g(), h(), k()}; }
