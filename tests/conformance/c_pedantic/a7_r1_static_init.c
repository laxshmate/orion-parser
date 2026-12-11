int arr[10];
static int k = &arr[9] - arr;
int get(void) { return k; }
