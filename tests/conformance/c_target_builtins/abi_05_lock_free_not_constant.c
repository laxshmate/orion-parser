/* audit8 R22(c): __atomic_is_lock_free is not a constant where the width is not inline (arm-linux-musleabi) */
enum { A = __atomic_is_lock_free(4, 0) };
