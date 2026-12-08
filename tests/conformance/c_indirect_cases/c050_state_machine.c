// States that name the next state.
struct ctx { int n; };
struct state { const struct state *(*run)(struct ctx *); };
static const struct state s_a, s_b, s_c;
static const struct state *run_a(struct ctx *c) { c->n++; return &s_b; }
static const struct state *run_b(struct ctx *c) { c->n++; return c->n > 3 ? &s_c : &s_a; }
static const struct state *run_c(struct ctx *c) { c->n++; return 0; }
static const struct state s_a = { run_a };
static const struct state s_b = { run_b };
static const struct state s_c = { run_c };
int main(void)
{
    struct ctx c = { 0 };
    const struct state *s = &s_a;
    while (s)
        s = s->run(&c); /*@ run_a run_b run_c */
    return c.n < 0;
}
