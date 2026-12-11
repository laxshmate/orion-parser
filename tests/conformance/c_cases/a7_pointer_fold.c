int arr[10];
struct S { char c; int a[4]; } gs;
static const int m[2][3] = { { 1, 2, 3 }, { 4, 5, 6 } };
enum { D = &arr[5] - &arr[1], E1 = (char *)&gs.a[2] - (char *)&gs, E2 = &arr[3] > &arr[1],
       E3 = &arr[0] == arr, E4 = &arr[10] - &arr[0], E5 = &m[1][2] - &m[0][0], E6 = m[1][2],
       E7 = (char *)&arr[1] - (char *)&arr[0], E8 = !!&gs };
char b1[&arr[7] - &arr[2]];
