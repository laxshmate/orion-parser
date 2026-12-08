// A callback with a user-data pointer, both kept in a struct.
typedef int (*cb_t)(void *, int);
struct hook { cb_t cb; void *ud; };
static int total;
static int add(void *ud, int x) { *(int *)ud += x; return x; }
static int mul(void *ud, int x) { *(int *)ud *= x; return x; }
static void fire(struct hook *h, int v) { h->cb(h->ud, v); /*@ add mul */ }
int main(void)
{
    struct hook h1 = { add, &total };
    struct hook h2 = { mul, &total };
    fire(&h1, 2);
    fire(&h2, 3);
    return total < 0;
}
