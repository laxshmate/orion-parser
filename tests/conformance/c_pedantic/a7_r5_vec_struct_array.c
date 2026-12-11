typedef int v4si __attribute__((vector_size(16)));
typedef int v6i __attribute__((vector_size(24)));
struct S { char c; v4si v; };
struct T { char c; v6i v; char d; };
v4si arr[3];
enum { SS = sizeof(struct S), AS = _Alignof(struct S), OV = __builtin_offsetof(struct S, v), ST = sizeof(struct T),
       SA = sizeof arr, SE = sizeof arr[0], OT = __builtin_offsetof(struct T, d) };
