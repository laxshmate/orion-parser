// A struct that holds the function is returned by value.
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int f(int x) { return x + 1; }
static struct ops make(void)
{
    struct ops s = { f };
    return s;
}
int main(void)
{
    return make().cb(1) < 0; /*@ f */
}
