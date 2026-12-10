struct A1 { char c; int x; } __attribute__((packed));
struct __attribute__((packed)) A2 { char c; int x; };
__attribute__((packed)) struct A3 { char c; int x; };
typedef struct { char c; int x; } __attribute__((packed)) A4;
typedef struct { char c; int x; } A5 __attribute__((packed));
struct A6 { char c; int x __attribute__((packed)); };
struct A7 { char c; __attribute__((packed)) int x; };
struct A8 { char c; int x; } __attribute__((packed)) a8var;
struct A9 { char c; int x; } a9var __attribute__((packed));
struct __attribute__((aligned)) A10 { char c; };
struct A11 { char c; int x __attribute__((aligned(16))); } __attribute__((packed));
#pragma pack(2)
struct A12 { char c; int x; double d; };
#pragma pack()
struct A13 { char c; long x : 40; char d : 4; } __attribute__((packed));
#pragma pack(push, 1)
struct A14 { char c; int x : 30; int y : 4; };
#pragma pack(pop)
struct A15 { char a; int b : 4; int c : 30; } __attribute__((packed));
typedef int I2 __attribute__((aligned(2)));
struct A16 { char c; I2 x; };
struct __attribute__((packed, aligned(4))) A17 { char c; int x; char d; };
struct A18 { char c; struct A1 s; };
union __attribute__((packed)) A19 { char c; int x; };
struct A20 { char c; _Alignas(8) int x; } __attribute__((packed));
#pragma pack(1)
struct A21 { char c; _Alignas(8) int x; };
#pragma pack()
#pragma pack(push, 4)
#pragma pack(push, 1)
#pragma pack(pop)
struct A22 { char c; double x; };
#pragma pack(pop)
struct A23 { char c; double x; };
#define S(T) enum { s_##T = sizeof(struct T), a_##T = _Alignof(struct T) };
S(A1) S(A2) S(A3) S(A6) S(A7) S(A8) S(A9) S(A10) S(A11) S(A12) S(A13) S(A14) S(A15) S(A16) S(A17) S(A18) S(A20) S(A21) S(A22) S(A23)
enum { s_A4 = sizeof(A4), a_A4 = _Alignof(A4), s_A5 = sizeof(A5), a_A5 = _Alignof(A5) };
enum { s_A19 = sizeof(union A19), a_A19 = _Alignof(union A19) };
enum { o14 = __builtin_offsetof(struct A12, d), o16 = __builtin_offsetof(struct A16, x), o17 = __builtin_offsetof(struct A17, d) };
_Static_assert(s_A1 == 5, "s_A1");
_Static_assert(a_A1 == 1, "a_A1");
_Static_assert(s_A2 == 5, "s_A2");
_Static_assert(a_A2 == 1, "a_A2");
_Static_assert(s_A3 == 8, "s_A3");
_Static_assert(a_A3 == 4, "a_A3");
_Static_assert(s_A6 == 5, "s_A6");
_Static_assert(a_A6 == 1, "a_A6");
_Static_assert(s_A7 == 5, "s_A7");
_Static_assert(a_A7 == 1, "a_A7");
_Static_assert(s_A8 == 5, "s_A8");
_Static_assert(a_A8 == 1, "a_A8");
_Static_assert(s_A9 == 8, "s_A9");
_Static_assert(a_A9 == 4, "a_A9");
_Static_assert(s_A10 == 16, "s_A10");
_Static_assert(a_A10 == 16, "a_A10");
_Static_assert(s_A11 == 32, "s_A11");
_Static_assert(a_A11 == 16, "a_A11");
_Static_assert(s_A12 == 14, "s_A12");
_Static_assert(a_A12 == 2, "a_A12");
_Static_assert(s_A13 == 7, "s_A13");
_Static_assert(a_A13 == 1, "a_A13");
_Static_assert(s_A14 == 6, "s_A14");
_Static_assert(a_A14 == 1, "a_A14");
_Static_assert(s_A15 == 6, "s_A15");
_Static_assert(a_A15 == 1, "a_A15");
_Static_assert(s_A16 == 6, "s_A16");
_Static_assert(a_A16 == 2, "a_A16");
_Static_assert(s_A17 == 8, "s_A17");
_Static_assert(a_A17 == 4, "a_A17");
_Static_assert(s_A18 == 6, "s_A18");
_Static_assert(a_A18 == 1, "a_A18");
_Static_assert(s_A20 == 16, "s_A20");
_Static_assert(a_A20 == 8, "a_A20");
_Static_assert(s_A21 == 5, "s_A21");
_Static_assert(a_A21 == 1, "a_A21");
_Static_assert(s_A22 == 12, "s_A22");
_Static_assert(a_A22 == 4, "a_A22");
_Static_assert(s_A23 == 16, "s_A23");
_Static_assert(a_A23 == 8, "a_A23");
_Static_assert(s_A4 == 5, "s_A4");
_Static_assert(a_A4 == 1, "a_A4");
_Static_assert(s_A5 == 8, "s_A5");
_Static_assert(a_A5 == 4, "a_A5");
_Static_assert(s_A19 == 4, "s_A19");
_Static_assert(a_A19 == 1, "a_A19");
_Static_assert(o14 == 6, "o14");
_Static_assert(o16 == 2, "o16");
_Static_assert(o17 == 5, "o17");
