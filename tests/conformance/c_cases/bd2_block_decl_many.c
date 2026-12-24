/* the same function declared in several blocks (nested, repeated) and a caller of its caller */
static int leaf(void) { return 0; }
static int mid(void);
void outer(void) {
    extern int top(void);
    {
        int mid(void);
        { extern int top(void); mid(); }
    }
    { int top(void); int top(void); }
}
static int mid(void) { return leaf() + leaf(); }
int top(void) { return mid(); }
void user(void) { extern void outer(void); outer(); }
