// A void * that carries a struct with a function, as in many C libraries.
typedef void (*notify_t)(int);
struct sub { notify_t on; int hits; };
static void bump(int v) { (void)v; }
static void deliver(void *ud, int v) { struct sub *s = ud; s->hits++; s->on(v); /*@ bump */ }
int main(void)
{
    struct sub s = { bump, 0 };
    deliver(&s, 1);
    return s.hits < 0;
}
