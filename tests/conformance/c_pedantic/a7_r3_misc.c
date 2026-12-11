enum {
  M1 = __builtin_eh_return_data_regno(0), M2 = __builtin_eh_return_data_regno(1),
  M3 = __atomic_always_lock_free(4, 0), M4 = __atomic_always_lock_free(16, 0), M5 = __atomic_always_lock_free(3, 0),
  M6 = __c11_atomic_is_lock_free(8), M7 = __atomic_is_lock_free(1, 0), M8 = __builtin_is_aligned(16, 8),
  M9 = __builtin_align_up(13, 8), M10 = __builtin_align_down(13, 8), M11 = __atomic_always_lock_free(8, 0)
};
