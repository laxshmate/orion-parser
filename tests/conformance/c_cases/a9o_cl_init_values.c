struct P { int x, y; };
struct Q { struct P p[2]; int z; };
struct S { char n[4]; int k; };
union U { int a; struct { int p, q; } s; };
enum {
  V1 = (struct Q){ .p = { {1,2},{3,4} }, .p[1].x = 5 }.p[1].y,
  V2 = (struct Q){ .p = { {1,2},{3,4} }, .p[1].x = 5 }.p[1].x,
  V3 = (struct S){ .n[2] = 7, "xy" }.k,
  V4 = (struct S){ .n[2] = 7, "xy" }.n[2],
  V5 = (struct P){ 1, 2, 3, .x = 4 }.x,
  V6 = (union U){ 1, 2, .s = {3,4} }.a,
  V7 = (struct S){ .n = "ab", .n = "cd" }.n[1]
};
int use(void) { return V1 + V2 + V3 + V4 + V5 + V6 + V7; }
