int a[];
int a[4];
extern int b[];
int b[2 + 3];
int c[2];
extern int c[];
int arr[];
int arr[3];
int d[] = {1, 2, 3};
extern int d[];
int use(void) { extern int c[]; return a[0] + b[1] + c[1] + arr[2] + d[2]; }
