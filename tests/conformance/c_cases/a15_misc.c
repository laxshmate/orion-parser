static int rec(int n) { return n ? rec(n - 1) : 0; }
int main(int argc, char **argv)
{
    int (*mp)(int, char **) = main;
    (void)mp; (void)argv;
    if (argc > 5) return main(argc - 1, argv);
    int x = rec(3);
    lbl: x--;
    if (x > 0) goto lbl;
    int lbl2 = 0; (void)lbl2;
    return x;
}
int (*const table[])(int, char **) = { main };
int call_table(void) { return table[0](0, 0); }
void ret_void(void) { return ret_void(); }
