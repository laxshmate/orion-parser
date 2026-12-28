void h(void) { __typeof__(int[]) x = { 1, 2 }; int kk[sizeof x == 8 ? 1 : -1]; __typeof__(x) z; int kz[sizeof z == 8 ? 1 : -1]; }
