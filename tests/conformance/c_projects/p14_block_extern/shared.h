/* a header function with block-scope declarations: one copy per unit, the node IDs of the second get "@unit" */
static inline int through(int x) {
    extern int q(int);
    extern int tab[2 + 1];
    return q(x) + tab[0];
}
