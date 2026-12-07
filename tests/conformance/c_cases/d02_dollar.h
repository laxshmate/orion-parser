/* '$' names declared in a header and used from d02_dollar_header.c */
#define HDR$MAX 4
#define HDR$CLAMP(x$) ((x$) > HDR$MAX ? HDR$MAX : (x$))
struct hdr$node { struct hdr$node *next$; int val$; };
static inline int hdr$val(const struct hdr$node *n$) { return n$ ? n$->val$ : 0; }
