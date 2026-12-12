typedef int v4si __attribute__((vector_size(16)));
struct P { v4si v; int k; };
enum { K = ((struct P){ { 1, 2 }, 9 }).k };
static v4si sv = { 1, 2, 3, K };
const int k = 7;
struct B { char a : k; int b : (0, 5); };
int use(void) {
  static int a[({ 2; })];
  return a[0] + sv[0] + K;
}
