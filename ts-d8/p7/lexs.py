"""attack: the scanner: words with escapes, numbers, strings, templates, unusual characters, in random and in ordinary code"""
import json,random,sys,re
r=random.Random(sys.argv[1])
K="abstract accessor any as asserts async await break case catch class const continue debugger declare default delete do else enum export extends finally for from function get global if implements import in infer instanceof interface is keyof let module namespace never new null of out override private protected public readonly require return satisfies set static super switch this throw try type typeof undefined unique using var void while with yield true a bc foo".split()
def esc(w):
    o=""; 
    for c in w: o+= c if r.random()<.7 else r.choice(["\\u%04x"%ord(c),"\\u{%x}"%ord(c),"\\u{%05X}"%ord(c)])
    return o if "\\" in o or r.random()<.2 else w[:-1]+"\\u%04x"%ord(w[-1])
N=["0","00","01","08","09.5","0x","0xF","0XfG","0b","0b12","0o7","0o8","1_0","1__0","1_","_1","1_.0","1.","1.e","1e","1e+","1e5","1e-_","1n","0n","01n","1.5n","1e3n","0x1n","0b1n",".5",".5.","1..a","1.a","1a","1in","08n","0_1","1._5","0x_1","0xg","5.toString","1e1_0","0B1","0O17","1_n","9007199254740993","1e999"]
Q=["'a","'a\\\nb'","'\\x4'","'\\x41'","'\\u12'","'\\u{110000}'","'\\u{}'","'\\u{61'","'\\8'","'\\07'","'\\0'","'\u2028'","\"\\","'\\u{ 61}'","`\\x`","`\\u{`","`\\01`","a`\\x`","a`\\u{zz}`","`${a}\\9`","'\\\r\n'","`a","`${","'"]
U=["\u00e9","\u200b","\u00a0","\ufeff","\u2028","\u2029","\x85","\x00","\x07","\ud83d\ude00","\U00020000","\u309b","\u2118","\uff41","\\","\\u","\\u{","\\u{}","\\u0031","\\u{61","\\x61","#","#!","#\\u0061","#a\\u{62}","@","\u00b7","a\u00b7","\u037a","\x1a","\x0b","\x0c","\u180e","\u3000","<<<<<<<","=======\n",">>>>>>>","|||||||","/*","*/","//","-->","<!--","/","/a","/a/gg","/a/\\u0067","/[/","/(/","/\\/","/a/\u00e9"]
T=[";","\n"," ","(",")","{","}","[","]",":",",",".","?.","=","=>","<",">","a","b","T","1","+","-","*","&","?","!","...","class C","type A =","let x =","x =","function f","if (a)","import","export","from 'm'","await","`${","}`","</a>","<a "]
C=["{0} x = 1;","x.{0};","x?.{0}","class C {{ {0} a }}","class C {{ {0}() {{}} }}","class C {{ a: {0} }}","type X = {0};","type X = {{ {0}: a }}","interface I {{ {0} a: b }}","{0} C {{}}","{0} (a) b","({{ {0}: 1 }})","({{ {0} }})","({{ {0} m() {{}} }})","f({0})","({0}) => 1","{0} => 1","let {0} = 1","let {{ {0} }} = a","import {0} from 'm'","import {{ {0} }} from 'm'","import {{ a as {0} }} from 'm'","export {{ {0} }}","export {0} a","{0}: a","enum E {{ {0} }}","enum {0} {{}}","x = {0} + 1","x = a {0} b","for (const a {0} b);","function {0}() {{}}","function f({0} a) {{}}","class C {{ constructor({0} a) {{}} }}","@{0} class C {{}}","async function f() {{ {0} a }}","function* g() {{ {0} a }}","{0} function f() {{}}","{0} class D {{}}","{0} namespace N {{}}","type X<{0} T> = T","type X = a extends {0} U ? 1 : 2","type X = ({0}: T) => R","type X = {0} T","type X = (a: b) => a {0} T","f<{0}>(x)","f<{0}.X>(x)","x = <{0}>a","x = <{0}></{0}>","x = <a {0}='1' />","x = <a>{0}</a>","{0} { a }","do a; {0} (b)","try {{}} {0} {{}}","switch (a) {{ {0} b: }}","new.{0}","import.{0}","x = {0}","/{0}/","`${{{0}}}`","{0}`a`","{0}\na","a\n{0}\nb","await {0}","export default {0}"]
S=set(); out=[]
while len(out)<int(sys.argv[2]):
    q=r.random(); w=lambda: r.choice([lambda:esc(r.choice(K)),lambda:esc(r.choice(K)),lambda:r.choice(N),lambda:r.choice(Q),lambda:r.choice(U)])()
    if q<.6:
        f=r.choice(C)
        try: s=f.format(w())
        except (KeyError,ValueError): s=f.replace("{0}",w()).replace("{{","{").replace("}}","}")
        if r.random()<.2: s=s.replace(";"," "+w()+";",1) if ";" in s else s+" "+w()
    elif q<.8: s="".join(r.choice([w,w,lambda:r.choice(T)])()+r.choice([" ",""]) for _ in range(r.randint(1,5)))
    else: s=r.choice(["class C { ","f(","x = ","let a = "])+w()+r.choice([" ","\n",""])+r.choice(T)+w()
    s=r.choice(["","","","","await /x/;\n","export {};\n"])+s+r.choice(["","",";","\nawait /x/;"])
    try: s.encode("utf-8")
    except UnicodeEncodeError: s=s.encode("utf-16","surrogatepass").decode("utf-16","replace")
    if s not in S: S.add(s); out.append({"name":r.choice(["x.ts","x.ts","x.mts","x.cts","x.tsx","x.d.ts"]),"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
