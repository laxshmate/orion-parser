// An array of structs with a name and a function: the dispatch table.
typedef int (*fn_t)(int);
struct entry { const char *name; fn_t fn; };
static int fa(int x) { return x + 1; }
static int fb(int x) { return x + 2; }
static int fc(int x) { return x + 3; }
static const struct entry tab[] = { { "a", fa }, { "b", fb }, { "c", fc } };
int main(void)
{
    int i, r = 0;
    for (i = 0; i < 3; i++)
        r += tab[i].fn(i); /*@ fa fb fc */
    return r < 0;
}
