/* matrix helpers: passing a non-const 2-D array to a const-qualified row pointer */
void print_matrix(const int (*m)[3], int rows);
double trace(int n, const double a[n][n]);
int grid[2][3];
double mat[4][4];
void show(void) {
  print_matrix(grid, 2);
  (void)trace(4, mat);
}
