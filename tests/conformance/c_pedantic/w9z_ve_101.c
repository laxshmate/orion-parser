typedef int E __attribute__((ext_vector_type(4)));int a[((E){1,2,3,4} + 1).y]; _Static_assert(sizeof a == 12, "");
