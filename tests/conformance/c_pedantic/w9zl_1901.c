enum a { A = 8 } a;
#pragma clang diagnostic ignored "-Wextra"
typedef int X __attribute__((vector_size(4 * (_Generic(1, int: sizeof(enum a *), default: 4)))));
