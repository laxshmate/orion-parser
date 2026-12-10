int fo\
o = 1;
int bar = fo\
o + 0x1\
0;
const char *s = "ab\
cd";
int f(void) { return foo +\
 bar; }
// comment with splice \
int hidden = 1;
int x = 1; /* block
*/ int y = 2;
int g(void) { int lo\
cal = x; re\
turn lo\
cal + y; }
