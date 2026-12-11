typedef int A[];
struct T { int x[2]; int y; };
enum {
  Y1 = sizeof((A){ 1, 2, 3 }), Y2 = sizeof((struct T[]){ 1, 2, 3, 4 }), Y3 = sizeof((char[]){ "ab" "cd" }),
  Y5 = sizeof((int[]){ }), Y6 = sizeof((unsigned short[]){ u"ab" }),
  Y7 = sizeof((int[]){ L"ab" }), Y8 = sizeof((char[]){ "abc", })
};
