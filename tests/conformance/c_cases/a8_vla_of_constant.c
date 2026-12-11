/* audit8 R19: an array whose element is a variable length array is one too (Clang's VariableArrayType) */
int f(int n, int m) {
  int b[3][m];
  typedef char row[n + 1];
  row r3[3];
  int (*q[3])[m];
  int c[3][4][m];
  return sizeof b + sizeof r3 + sizeof q + sizeof c;
}
