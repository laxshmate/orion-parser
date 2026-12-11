/* Latin-1 bytes (audit8 R15/A7): a comment café, an ordinary string and character constant with a byte that
   is not UTF-8 (GNU mode: the bytes; the strict analysis rejects them) */
static const char name[] = "café";
enum { LEN = sizeof("café"), CH = 'é', TWO = 'aé' };
int pick(int x) {
    switch (x) {
    case 'é': return LEN;
    case 'aé': return CH;
    default: return name[3] + TWO;
    }
}
