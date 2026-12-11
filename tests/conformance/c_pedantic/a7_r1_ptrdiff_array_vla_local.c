int arr[10];
void f(void) { char b[&arr[7] - &arr[2]]; (void)b; }
