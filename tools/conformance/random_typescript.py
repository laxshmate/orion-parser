"""Random TypeScript for check_ts_two_parsers.py: nested code, words with several meanings in every place of a name, and escapes in them."""
import random
import re

NAMES = ("a b c T U abstract accessor as asserts async await constructor declare defer from get global implements in infer interface is keyof let module "
         "namespace of out override package private protected public readonly require satisfies set static type undefined unique using yield").split()
MODIFIERS = "abstract accessor async const declare default export in out override private protected public readonly static".split()
RESERVED = "break case catch class const default delete do else enum export extends false for function if import in instanceof new null return super switch this throw true typeof var void while with".split()
RULES = {
    "file": ["$statement", "$statement\n$statement", "export {};\n$statement", "$statement\nawait $primary;\nexport {};", "await $primary\n$statement\nexport {};"],
    "statement": ["$expression;", "let $binding = $expression;", "const $binding: $type = $expression;", "class $name$bases { $member }", "class $name { $member; $member }",
                  "abstract class $name<$parameter1> { $member }", "interface $name extends $base, $base { $signature }", "interface $name { $signature; $signature }",
                  "type $name = $type;", "type $name<$parameter1> = $type;", "function $name($parameter) { $statement }", "async function $name($parameter): $type { $statement }",
                  "function* $name() { $statement }", "enum $name { $name, $name = $expression }", "namespace $name { $statement }", "declare namespace $name.$name { $statement }",
                  "declare let $name: $type;", "import $name from 'm';", "import type $name from 'm';", "import { $name, type $name, $word as $name } from 'm';", "import $name = $name.$name;",
                  "import type { type } from 'm';", "export { $name as $word };", "export type $name = $type;", "export default $expression;", "export interface $name { $signature }",
                  "if ($expression) $statement else $statement", "for (const $binding of $expression) $statement", "$name: $statement", "{ $statement }", "return\n$statement",
                  "@$primary class $name { @$primary $member }", "try { $statement } catch ($binding) { $statement }", "using $name = $expression;", "throw $expression;",
                  "switch ($expression) { case $expression: $statement }", "$expression\n$expression"],
    "expression": ["$primary", "$primary", "$name", "($expression, $expression)", "($parameter) => $expression", "async ($parameter): $type => $expression", "$name => $expression", "async $name => { $statement }",
                   "<$name,>($parameter): $type => $expression", "$expression + $primary", "$primary as $type", "$primary satisfies $type", "$primary ? $primary : $expression",
                   "$primary ? ($name) : $name => $primary", "$primary ? ($name): $type => $primary : $primary", "$primary = $expression", "await $primary", "typeof $primary", "$primary < $primary > $primary",
                   "class $name$bases { $member }", "function* ($parameter) { yield $expression }", "`a${$expression}b`", "[$expression, , ...$primary]", "{ $property, $property }"],
    "primary": ["$name", "$name", "1", "'s'", "/x/g", "($expression)", "$primary.$word", "$primary?.$word", "$primary?.[$expression]", "$primary?.($expression)", "$primary?.<$type>($expression)", "$primary?.`x`", "$primary!!", "$primary[$expression]", "$primary($expression)",
                "$primary<$type>($expression)", "$primary<$type>", "new $primary<$type>", "new $primary($expression)", "$primary!", "$primary`x`", "this", "({ $property, $property })", "[$expression]"],
    "property": ["$name", "$word: $expression", "[$expression]: $expression", "$word($parameter) { $statement }", "async $word() { $statement }", "get $word() { $statement }", "...$expression", "$modifier $name: $expression"],
    "bases": ["", " extends $primary", " extends $base", " extends $base implements $base", " implements $base, $base"],
    "base": ["$primary<$type>", "$primary", "new $name<$type>", "$name?.$name<$type>", "$name<$type>"],
    "member": ["$name = $expression", "$word: $type", "$modifier $word", "$modifier $modifier $name = $expression", "$word($parameter): $type { $statement }", "$modifier $name($parameter) { $statement }",
               "[$name: $type]: $type", "[$modifier $name]: $type", "[$expression] = $expression", "static { $statement }", "get $name() { $statement }", "$name\n$name", "constructor($modifier $name: $type) {}"],
    "signature": ["$word: $type", "$word?: $type", "$word($parameter): $type", "$modifier $word: $type", "[$name: $type]: $type", "[$modifier $name]: $type", "[$expression]: $type", "new ($parameter): $type", "($parameter): $type",
                  "get $name(): $type", "readonly [$name: $type]: $type"],
    "parameter": ["$name", "$name?: $type", "$binding: $type", "$binding = $expression", "...$name: $type", "$name, $name", "", "this: $type"],
    "parameter1": ["$name", "in $name", "in out $name", "const $name", "$name extends $type = $type"],
    "binding": ["$name", "$name", "{ $name, $name: $name }", "[$name, , ...$name]", "{ $name = $expression, ...$name }"],
    "type": ["$name", "$name", "string", "$name<$type>", "$name.$name", "$type[]", "$type | $type", "$type & $type", "($type)", "($parameter) => $type", "(($name: $type) => $type)", "new ($parameter) => $type", "{ $signature; $signature }",
             "{ readonly [$word in $type as $type]?: $type }", "[$word: $type, $word?: $type]", "[$type, ...$type]", "$type extends $type ? $type : $type", "$type extends infer $name extends $type ? $type : $type", "(infer $name extends $type ? $type : $type)",
             "keyof $type", "readonly $type[]", "typeof $name.$name<$type>", "$type[$type]", "`a${$type}`", "import('m').$name<$type>", "-1", "abstract new () => $type", "{ ({ $name }: $type): $type }", "({ $name = $expression }: $type) => $type"],
    "name": NAMES, "modifier": MODIFIERS}
PLACE = re.compile(r"\$(\w+)")
BOUNDARY = re.compile(r"(?<=[\w)\]}>.,;:=(\[{<!]) ?(?=[\w(\[{<}!?@.])")


def escaped(random_, word):
    at = random_.randrange(len(word))
    return word[:at] + random_.choice(("\\u%04x", "\\u{%x}")) % ord(word[at]) + word[at + 1:]


def text(random_, rule, depth):
    if rule in {"name", "word"}:
        word = random_.choice(NAMES[:5]) if random_.random() < .6 else random_.choice(NAMES + RESERVED * (rule == "word"))
        return escaped(random_, word) if random_.random() < .03 else word
    choices = RULES[rule]
    if depth <= 0:
        choices = [choice for choice in choices if choice.count("$") == choice.count("$name") + choice.count("$word")] or ["$name"]
    return PLACE.sub(lambda place: text(random_, place[1], depth - 1), random_.choice(choices))


def inputs(seed, count):
    random_ = random.Random(seed)
    for _ in range(count):
        source = text(random_, "file", random_.choice((2, 3, 3, 4, 5)))
        if random_.random() < .4:
            places = [place for place in BOUNDARY.finditer(source) if place[0] or not re.fullmatch(r"\w\w|\.\.|\?\.|=>", source[place.start() - 1:place.end() + 1])]
            for place in sorted(random_.sample(places, min(len(places), random_.choice((1, 2, 5)))), key=lambda place: -place.start()):
                source = source[:place.start()] + random_.choice(("\n", "\n", "/**/", " // c\n")) + source[place.end():]
        yield random_.choice(("x.ts", "x.ts", "x.mts", "x.cts", "x.d.ts")), source
