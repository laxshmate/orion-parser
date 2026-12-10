int arr[];
void f(void) {
  extern int arr[10];
  int n = sizeof arr;
  (void)n;
}
int arr[10];
enum { K = sizeof arr };
