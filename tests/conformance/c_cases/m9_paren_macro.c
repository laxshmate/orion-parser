#define ON (1U)
#define MASK (0x03U)
typedef unsigned char u8;
u8 st, raw, m;
void f(void) {
  if (st == ON) { m = (u8)(raw & MASK); }
}
