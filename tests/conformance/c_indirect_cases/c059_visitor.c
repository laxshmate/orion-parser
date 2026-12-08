// A visitor handed down a recursion.
typedef int (*visit_t)(int, int);
struct tree { int v; struct tree *l, *r; };
static int sum(int acc, int v) { return acc + v; }
static int peak(int acc, int v) { return acc > v ? acc : v; }
static int walk(const struct tree *t, visit_t fn, int acc)
{
    if (!t) return acc;
    acc = walk(t->l, fn, acc);
    acc = fn(acc, t->v); /*@ sum peak */
    return walk(t->r, fn, acc);
}
int main(void)
{
    struct tree l = { 1, 0, 0 }, r = { 3, 0, 0 }, root = { 2, &l, &r };
    return walk(&root, sum, 0) + walk(&root, peak, 0) < 0;
}
