typedef int T;
static int s(void) { return 1; }
extern int s(void);
int t(void);
static int t2(void) { return 2; }
int names(void)
{
    T x = 1;
    {
        int T = 3;          /* variable hides typedef */
        x += T;
        T++;
    }
    T y = (T)x;
    int s_ = s() + t2();
    {
        int t2 = 4;          /* hides function */
        s_ += t2;
    }
    return x + y + s_ + t();
}
int t(void) { return 0; }
