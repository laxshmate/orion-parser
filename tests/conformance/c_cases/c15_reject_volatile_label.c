/* rejected (clang too): a qualifier on an asm label */
extern int r __asm__ volatile ("rr");
