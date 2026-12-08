// A member of a struct: one container per struct type and member name.
typedef int (*fn_t)(int);
struct ops { fn_t cb; int id; };
static int f(int x) { return x + 1; }
int main(void)
{
    struct ops s;
    s.cb = f;
    s.id = 3;
    return s.cb(1) < 0; /*@ f */
}
