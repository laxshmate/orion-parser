from lib import F
f=F("typescript/estree.py"); r=f.r
f.cut('''@handler("TSNonNullExpression")
def non_null''','''@handler("TSInstantiationExpression")''','''_LINKS = {"MemberExpression": "object", "CallExpression": "callee", "TSNonNullExpression": "expression", "TaggedTemplateExpression": "tag"}


def chained(top):
    """The accesses, calls and assertions behind each other from a node on, with a ChainExpression around each part that has an optional one.

    A tagged template divides them: the reference puts the chain around the tag only, and what follows starts a new part.
    """
    start = top["range"][0]
    node, first, holder, optional, result = top, top, None, False, top

    def close():
        nonlocal result
        if optional:
            chain = {"type": "ChainExpression", "expression": first, "range": list(first["range"])}
            if holder is None:
                result = chain
            else:
                holder["tag"] = chain

    while node["type"] in _LINKS:
        key = _LINKS[node["type"]]
        child = node[key]
        inner = child["expression"] if child["type"] == "ChainExpression" else child
        inside = inner["range"][0] == start    # otherwise it stands in parentheses
        if inside:
            child = node[key] = inner          # the grammar has closed the chain before "!"
        if key == "tag":
            close()
            first, holder, optional = child, node, False
        else:
            optional = optional or bool(node.get("optional"))
        if not inside:
            break
        node = child
    close()
    return result


@handler("TSNonNullExpression")
def non_null(self, node):
    return chained(node) if "range" in node else None


@handler("ChainExpression")
def chain_expression(self, node):
    return chained(node["expression"]) if "range" in node["expression"] else None


''')
r('''    elif argument["type"].startswith("TS"):''','''    elif argument["type"].startswith(("TS", "JSDoc")):''',0)
r('''    if argument["type"].startswith("TS"):''','''    if argument["type"].startswith(("TS", "JSDoc")):''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
r('''            elif (same_line or token.lexpos in self.decisions["base arguments"]) and accepts_lookahead(parser, "TYPE_LT"):''',
'''            elif ((same_line or token.lexpos in self.decisions["base arguments"] or token.lexpos in self.decisions["type arguments"])
                  and accepts_lookahead(parser, "TYPE_LT")):''')
f.w()
