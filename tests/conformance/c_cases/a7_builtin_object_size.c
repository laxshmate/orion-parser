int arr[10];
struct S { int a; char b[6]; } s;
enum {
  O1 = __builtin_object_size(arr, 0), O2 = __builtin_object_size(&arr[3], 0), O3 = __builtin_object_size(&arr[3], 1),
  O4 = __builtin_object_size(&s.b[2], 0), O5 = __builtin_object_size(&s.b[2], 1), O6 = __builtin_object_size(&s, 3),
  O7 = __builtin_object_size(s.b, 1), O9 = __builtin_object_size(&s.a, 1), O12 = __builtin_object_size(&s, 1),
  O13 = __builtin_object_size(&arr[12], 0), O14 = __builtin_object_size(&s.b[6], 1), O15 = __builtin_object_size(&arr, 2)
};
