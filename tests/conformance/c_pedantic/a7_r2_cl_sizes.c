struct S { int a; double d; };
enum {
  Z1 = sizeof (char[]){ "abc" }, Z3 = sizeof((struct S){ 0 }), Z4 = sizeof((int[]){ [9] = 1 }),
  Z6 = sizeof(__typeof__((int[]){ 1, 2 })), Z7 = sizeof((char[][3]){ "ab", "cd" }),
  Z8 = sizeof((int[][2]){ 1, 2, 3 }), Z9 = sizeof((int[][2]){ [1][1] = 5, 6 }), Z10 = sizeof((struct S[]){ 1, 2.0, 3 }),
  Z11 = sizeof((char[]){ 'a', 'b' }), Z12 = sizeof((int[]){ [2 ... 5] = 1 }), Z13 = sizeof((struct S[]){ { 1 }, [3] = { 2 } }),
  
};
