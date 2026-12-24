/* a block-scope extern of a file-scope variable: the file-scope initializer is not part of the function */
int h(void) { return 1; }
int size = sizeof(h());
static int deep(void) { return h(); }
int width = sizeof(deep());
void a(void) {
    extern int size;
    extern int width;
    size = width;
}
