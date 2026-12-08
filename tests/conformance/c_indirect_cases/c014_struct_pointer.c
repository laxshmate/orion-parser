// Writes and reads through a pointer to a struct.
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int f(int x) { return x + 1; }
static void install(struct ops *o) { o->cb = f; }
int main(void)
{
    struct ops s;
    struct ops *p = &s;
    install(p);
    return p->cb(1) < 0; /*@ f */
}
