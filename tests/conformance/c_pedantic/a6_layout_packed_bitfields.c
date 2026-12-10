enum __attribute__((packed)) E1 { e1a, e1b = 200 };
enum __attribute__((packed)) E2 { e2a = -1, e2b = 200 };
enum E3 { e3a = 70000 } __attribute__((packed));
typedef struct { int x __attribute__((aligned(8))); char c; } T1;
typedef struct { struct { char a; int b __attribute__((packed)); } in; char c; } T2;
struct S3 { char c; int x; } __attribute__((packed, aligned(2)));
struct S4 { char c; struct S3 s; double d; } __attribute__((aligned));
struct S5 { short a; int b : 20; int c : 20; } __attribute__((packed));
#pragma pack(push, 2)
struct S6 { char a; int b : 20; int c : 20; long long d; };
#pragma pack(pop)
struct S7 { char a; int : 0; char b; } __attribute__((packed));
struct S8 { char a; int b : 3 __attribute__((aligned(4))); char c; };
union U9 { char a; int b : 20; } __attribute__((packed));
enum { s1 = sizeof(enum E1), s2 = sizeof(enum E2), s3 = sizeof(enum E3), t1 = sizeof(T1), a1 = _Alignof(T1),
  t2 = sizeof(T2), a2 = _Alignof(T2), s3s = sizeof(struct S3), s3a = _Alignof(struct S3), s4 = sizeof(struct S4),
  s4a = _Alignof(struct S4), s5 = sizeof(struct S5), s6 = sizeof(struct S6), s6a = _Alignof(struct S6),
  s7 = sizeof(struct S7), s8 = sizeof(struct S8), o8 = __builtin_offsetof(struct S8, c), u9 = sizeof(union U9),
  o6 = __builtin_offsetof(struct S6, d) };
_Static_assert(e1b == 200, "e1b");
_Static_assert(e2a == -1, "e2a");
_Static_assert(e2b == 200, "e2b");
_Static_assert(e3a == 70000, "e3a");
_Static_assert(s1 == 1, "s1");
_Static_assert(s2 == 2, "s2");
_Static_assert(s3 == 4, "s3");
_Static_assert(t1 == 8, "t1");
_Static_assert(a1 == 8, "a1");
_Static_assert(t2 == 6, "t2");
_Static_assert(a2 == 1, "a2");
_Static_assert(s3s == 6, "s3s");
_Static_assert(s3a == 2, "s3a");
_Static_assert(s4 == 16, "s4");
_Static_assert(s4a == 16, "s4a");
_Static_assert(s5 == 7, "s5");
_Static_assert(s6 == 14, "s6");
_Static_assert(s6a == 2, "s6a");
_Static_assert(s7 == 5, "s7");
_Static_assert(s8 == 8, "s8");
_Static_assert(o8 == 5, "o8");
_Static_assert(u9 == 3, "u9");
_Static_assert(o6 == 6, "o6");
