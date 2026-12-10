/* wire-format header, as in network / file-format code */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
struct __attribute__((packed)) eth_hdr { u8 dst[6]; u8 src[6]; u16 type; };
struct ip_hdr { u8 vhl; u8 tos; u16 len; u32 saddr; u32 daddr; u8 opt; } __attribute__((packed));
#pragma pack(push, 1)
struct rec { u8 tag; u32 value; };
#pragma pack(pop)
struct __attribute__((aligned(64))) cacheline { int v; };
_Static_assert(sizeof(struct eth_hdr) == 14, "eth header is 14 bytes");
_Static_assert(sizeof(struct ip_hdr) == 13, "ip header");
_Static_assert(sizeof(struct rec) == 5, "packed record");
_Static_assert(_Alignof(struct cacheline) == 64, "cache line aligned");
int hdr_len(const struct ip_hdr *h) { return h->len; }
