int later(int);
int value;

int caller(void)
{
    extern int ext_only(int);          /* block-scope extern declaration */
    int helper(int);                   /* block-scope function declaration */
    int r = ext_only(1) + helper(2);
    {
        int later = 5;                 /* local var hides function */
        r += later;
    }
    r += later(3);
    return r;
}

int helper(int x) { return x * 2; }
int later(int x) { return helper(x) + value; }

static int st(void);
int use_st(void) { return st(); }
static int st(void) { return 1; }
extern int st2(void);
int st2(void) { return st(); }
