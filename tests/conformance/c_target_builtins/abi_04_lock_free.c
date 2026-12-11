/* audit8 R22(c): __atomic_always_lock_free against MaxAtomicInlineWidth (AArch64 16 bytes, arm-linux-musleabi 0) */
#define LP64 (sizeof(long) == 8)
_Static_assert(__atomic_always_lock_free(1, 0) == LP64 && __atomic_always_lock_free(4, 0) == LP64, "small");
_Static_assert(__atomic_always_lock_free(8, 0) == LP64 && __atomic_always_lock_free(16, 0) == LP64, "wide");
_Static_assert(!__atomic_always_lock_free(32, 0) && !__atomic_always_lock_free(3, 0), "too wide, not a power of 2");
