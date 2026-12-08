/* Records which function was entered from which call site (check_c_indirect_calls.py).
 *
 * Compile the program with -finstrument-functions and link this file (compiled WITHOUT it).  Every function
 * entry calls __cyg_profile_func_enter(this_fn, call_site): call_site is the address after the call
 * instruction in the caller, which addr2line turns into file:line.  Distinct (call_site, this_fn) pairs are
 * kept in a hash table and written, with their counts, to the file named by $IND_OUT when the program ends.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define NOINST __attribute__((no_instrument_function))
#define SLOTS (1u << 20)

struct entry { uintptr_t site, fn; unsigned long count; };
static struct entry table[SLOTS];
static unsigned used;

NOINST void __cyg_profile_func_enter(void *fn, void *site)
{
    uint64_t hash = ((uint64_t)(uintptr_t)site * 0x9E3779B97F4A7C15ull) ^ ((uint64_t)(uintptr_t)fn * 0xC2B2AE3D27D4EB4Full);
    unsigned slot = (unsigned)(hash >> 40) & (SLOTS - 1);
    for (;;) {
        struct entry *e = &table[slot];
        if (e->fn == 0) {
            if (used + 1 >= SLOTS) return;
            e->site = (uintptr_t)site; e->fn = (uintptr_t)fn; e->count = 1; used++;
            return;
        }
        if (e->site == (uintptr_t)site && e->fn == (uintptr_t)fn) { e->count++; return; }
        slot = (slot + 1) & (SLOTS - 1);
    }
}

NOINST void __cyg_profile_func_exit(void *fn, void *site) { (void)fn; (void)site; }

__attribute__((destructor, no_instrument_function)) static void dump(void)
{
    const char *path = getenv("IND_OUT");
    FILE *out;
    unsigned i;
    if (!path || !(out = fopen(path, "w"))) return;
    for (i = 0; i < SLOTS; i++)
        if (table[i].fn)
            fprintf(out, "%lx %lx %lu\n", (unsigned long)table[i].site, (unsigned long)table[i].fn, table[i].count);
    fclose(out);
}
