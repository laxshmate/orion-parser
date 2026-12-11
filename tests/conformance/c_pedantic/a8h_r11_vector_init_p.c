typedef int v4si __attribute__((vector_size(16)));
int n = ((v4si){1,2,3,4})[1];
