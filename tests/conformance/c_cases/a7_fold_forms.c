int g;
void fn(void);
const int k = 4;
enum { A = "abc"[1], B = *"abc", C = fn != 0, D = (int){ 3 } + 1, E = ((const int[]){ 3, 4 })[1],
       F = 1 + k };
