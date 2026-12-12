typedef int v4si __attribute__((vector_size(16)));
enum { A = ( (v4si){ 1, 2, 3, 4 } )[2] };
