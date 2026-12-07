int f(int);
int g2(void)
{
    __typeof__(f(4)) v = 0;
    return v;
}
