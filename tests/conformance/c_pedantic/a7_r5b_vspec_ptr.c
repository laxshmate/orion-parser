typedef __attribute__((vector_size(16))) int *vsp;
enum { S1 = sizeof(vsp), S2 = sizeof(*(vsp)0) };
