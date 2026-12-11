int arr[10];
enum { X = sizeof(&arr[5] - &arr[1]) };
