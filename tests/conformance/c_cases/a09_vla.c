int dim(int);
int dim2(int);
int vla(int n, int arr[dim(n)])
{
    int a[dim(n)];
    typedef int T[dim2(n)];
    T t;
    int r = sizeof(int[dim(n + 1)]);
    r += sizeof(a) + sizeof(t);
    int (*p)[dim2(n)] = 0;
    (void)p;
    return r + arr[0];
}
