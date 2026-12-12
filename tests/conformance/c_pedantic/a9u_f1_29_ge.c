typedef int v4si __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
typedef float e4f __attribute__((ext_vector_type(4)));
int g; double gd; _Float16 gh; int *gp;
void f(v4si v, v4f w, e4f e) {
  enum { G = _Generic(__builtin_nondeterministic_value(gd), int: 1, float: 2, double: 3, _Float16: 4, unsigned: 5, default: 6) };
  int (*q)[G] = 0; (void)q;
}
