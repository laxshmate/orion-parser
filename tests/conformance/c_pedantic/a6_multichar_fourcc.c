/* FourCC tags as multi-character constants (RIFF / QuickTime style code) */
enum chunk { RIFF = 'RIFF', WAVE = 'WAVE', FMT_ = 'fmt ', DATA = 'data' };
_Static_assert(RIFF != WAVE, "tags must differ");
_Static_assert('ab' == 0x6162, "GCC/Clang multi-char value");
int classify(unsigned tag) {
  switch (tag) {
  case 'RIFF': return 1;
  case 'WAVE': return 2;
  case 'fmt ': return 3;
  case 'data': return 4;
  }
  return 0;
}
