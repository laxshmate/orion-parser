#pragma clang diagnostic ignored "-Wgnu-alignof-expression"
int g; int x __attribute__((aligned(_Alignof(g))));
