from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/random_typescript.py"); r=f.r
r('''"$primary?.($expression)", ''','''"$primary?.($expression)", "$primary?.<$type>($expression)", "$primary?.`x`", "$primary!!", ''')
r('''PLACE = re.compile(r"\\$(\\w+)")
''','''PLACE = re.compile(r"\\$(\\w+)")
BOUNDARY = re.compile(r"(?<=[\\w)\\]}>.,;:=(\\[{<!]) ?(?=[\\w(\\[{<}!?@.])")
''')
r('''        source = text(random_, "file", random_.choice((2, 3, 3, 4, 5)))
''','''        source = text(random_, "file", random_.choice((2, 3, 3, 4, 5)))
        if random_.random() < .4:
            places = [place for place in BOUNDARY.finditer(source) if place[0] or not re.fullmatch(r"\\w\\w|\\.\\.|\\?\\.|=>", source[place.start() - 1:place.end() + 1])]
            for place in sorted(random_.sample(places, min(len(places), random_.choice((1, 2, 5)))), key=lambda place: -place.start()):
                source = source[:place.start()] + random_.choice(("\\n", "\\n", "/**/", " // c\\n")) + source[place.end():]
''')
f.w()
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_diag_variants.py"); r=f.r
r('''"export as const a = { b: await /x/ };", ''','''"export as const a = { b: await /x/ };", "a?.\\n<T>();", "a?.b\\n<T>`x`;", "type T = import(?);", "a?.b`x`.c;", "a?.b`x`!;", "a?.b`x``y`();", "a?.b`x`?.c;", "a?.b!!;", "a?.b!!.c;", "(a?.b!)`x`!.c;",
    "(a?.b)`x`.c;", "a?.b/*)*/!;", "a?.`x`.b;", ''')
f.w()
