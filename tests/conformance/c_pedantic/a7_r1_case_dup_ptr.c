int arr[10];
int f(int x) { switch (x) { case &arr[3] - &arr[0]: return 1; case 3: return 2; } return 0; }
