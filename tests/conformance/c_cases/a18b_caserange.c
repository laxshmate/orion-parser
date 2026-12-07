int f(int);
int g1(int x)
{
    switch (x) { case 1 ... 3: return 1; default: break; }
    return 0;
}
