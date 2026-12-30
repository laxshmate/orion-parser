import com.sun.source.tree.AnnotationTree;
import com.sun.source.tree.AssignmentTree;
import com.sun.source.tree.BindingPatternTree;
import com.sun.source.tree.BreakTree;
import com.sun.source.tree.CatchTree;
import com.sun.source.tree.ClassTree;
import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.CompoundAssignmentTree;
import com.sun.source.tree.ContinueTree;
import com.sun.source.tree.EnhancedForLoopTree;
import com.sun.source.tree.ForLoopTree;
import com.sun.source.tree.IdentifierTree;
import com.sun.source.tree.LabeledStatementTree;
import com.sun.source.tree.LambdaExpressionTree;
import com.sun.source.tree.MemberReferenceTree;
import com.sun.source.tree.MemberSelectTree;
import com.sun.source.tree.MethodTree;
import com.sun.source.tree.NewClassTree;
import com.sun.source.tree.ParenthesizedTree;
import com.sun.source.tree.Tree;
import com.sun.source.tree.TryTree;
import com.sun.source.tree.TypeParameterTree;
import com.sun.source.tree.UnaryTree;
import com.sun.source.tree.VariableTree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.SourcePositions;
import com.sun.source.util.TreePath;
import com.sun.source.util.TreePathScanner;
import com.sun.source.util.TreeScanner;
import com.sun.source.util.Trees;
import com.sun.tools.javac.api.BasicJavacTask;
import com.sun.tools.javac.code.Flags;
import com.sun.tools.javac.code.Kinds;
import com.sun.tools.javac.code.Symbol;
import com.sun.tools.javac.code.Types;
import com.sun.tools.javac.tree.JCTree;
import com.sun.tools.javac.tree.TreeInfo;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import javax.lang.model.element.Element;
import javax.lang.model.element.ElementKind;
import javax.lang.model.element.TypeElement;
import javax.lang.model.element.VariableElement;
import javax.lang.model.type.DeclaredType;
import javax.lang.model.type.TypeMirror;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaFileObject;
import javax.tools.ToolProvider;

/**
 * Attribution reference for Java SE 21: what every identifier means (Trees.getElement after JavacTask.analyze()).
 *
 * <p>{@code JavaAttrOracle [--patch MODULE=ROOT | --release] [--separate] FILE...}: all files are one compilation;
 * {@code --separate}: one compilation per file (the cases), {@code A+B+C}: of several.  {@code @LIST} as a file name reads the names from a file.
 * Run with {@code --add-exports} of com.sun.tools.javac.{api,code,tree,util} of jdk.compiler: "effectively final" and the
 * position {@code JCTree.pos} are not in the public API.
 *
 * <p>Output, tab separated.  {@code error PATH LINE CODE} for the errors, then per file {@code file PATH accepted}
 * ({@code rejected}: the file or the whole compilation has an error; nothing follows), then sorted lines without duplicates:
 *
 * <pre>
 * n END NAME KIND REF [CLASS]   a use: IDENTIFIER, the last name of a MEMBER_SELECT or MEMBER_REFERENCE; END: where it ends;
 *                         CLASS: for the simple name of an instance field, the class whose instance has it
 * a END ACCESS OWNER BETWEEN   the same use, when it is a variable or something this file declares; ACCESS: read, write or
 *                         readwrite, `-` for a type; OWNER: `closure` for a local variable of another method, lambda or
 *                         class body, else `own`, `-` for a member or a type; BETWEEN: `open` when a type between the use
 *                         and its declaration has a supertype from elsewhere (it may have a member of the name), else `closed`; `known`: the same for
 *                         a type, and no field of its name can be inherited either (it would come first in `T.x`); `-`: not in this file
 * o END this|super REF    `this` / `super` (not the constructor call): the class of the symbol; for `this` + its type
 * v POS NAME KIND FLAGS CONSTANT DECLARED TYPE VARARGS   a declared variable; FLAGS of s (static) f (final) e (effectively
 *                         final); DECLARED: local, for, ... ; TYPE: as written, `var`, or `-` when nothing is written
 * c POS KIND              a declared variable that is used from another method, lambda or class body
 * t END KIND NAME NESTING QUALIFIED   a declared type: binary name, top / member / local / anonymous, name with dots
 * p POS NAME              a type variable
 * m POS NAME KIND STATIC BODY VARARGS THROWS RETURNS PARAMETERS   a method or constructor that is written (types as
 *                         written; VARARGS, STATIC, BODY: true or false)
 * l START END             a lambda
 * j START TARGET          a labelled break / continue: the position of the labelled statement
 * </pre>
 *
 * The type of an anonymous class is in javac's tree twice, as the same nodes: behind {@code new} and as what the class
 * extends or implements ({@code Attr.visitAnonymousClassDefinition}).  Every name of it is given once, where javac looks it
 * up: what is in an annotation belongs to the class, the rest (also the name of the annotation) stands behind {@code new}.
 *
 * REF: {@code =N} declared in this file (the position of the name; the end of the range for a type),
 * {@code @PATH:N} in another file of the compilation, {@code ~name} elsewhere, {@code -} no answer.
 * Offsets are UTF-16 code units; trees without a position (made by javac) are left out.
 */
class JavaAttrOracle {
    public static void main(String[] args) throws Exception {
        var version = Runtime.version();
        if (!version.version().equals(List.of(21, 0, 2)) || version.build().orElse(-1) != 13) {
            throw new IllegalStateException("Expected OpenJDK 21.0.2+13, found " + version);
        }
        var options = new ArrayList<>(List.of("-proc:none", "-XDallowStringFolding=false", "-Xmaxerrs", "100000", "-nowarn",
                "-XDshould-stop.ifError=FLOW"));
        var names = new ArrayList<String>();
        boolean separate = false;
        for (int i = 0; i < args.length; i++) {
            if (args[i].equals("--patch")) {
                options.addAll(List.of("--patch-module", args[++i]));
            } else if (args[i].equals("--release")) {
                options.addAll(List.of("--release", "21"));
            } else if (args[i].equals("--separate")) {
                separate = true;
            } else if (args[i].startsWith("@")) {
                names.addAll(Files.readAllLines(Path.of(args[i].substring(1))));
            } else {
                names.add(args[i]);
            }
        }
        var out = new PrintStream(System.out, false, StandardCharsets.UTF_8);
        if (separate) {
            for (String name : names) {
                try {
                    run(options, List.of(name.split("\\+")), out);
                } catch (RuntimeException crash) {      // javac itself fails on some programs (java_scope_fuzz.py)
                    name = name.split("\\+")[0];
                    out.println("error\t" + name + "\t0\tcrash " + crash);
                    out.println("file\t" + name + "\trejected");
                }
            }
        } else {
            run(options, names, out);
        }
        out.flush();
    }

    private record Place(CompilationUnitTree unit, long position) {}

    private static void run(List<String> options, List<String> names, PrintStream out) throws Exception {
        var compiler = ToolProvider.getSystemJavaCompiler();
        var diagnostics = new DiagnosticCollector<JavaFileObject>();
        try (var files = compiler.getStandardFileManager(null, null, StandardCharsets.UTF_8)) {
            var task = (JavacTask) compiler.getTask(null, files, diagnostics, options, null,
                    files.getJavaFileObjectsFromPaths(names.stream().map(Path::of).toList()));
            var trees = Trees.instance(task);
            var units = new ArrayList<CompilationUnitTree>();
            for (var unit : task.parse()) units.add(unit);
            task.analyze();
            var types = Types.instance(((BasicJavacTask) task).getContext());
            boolean failed = false;
            for (var d : diagnostics.getDiagnostics()) {
                if (d.getKind() == Diagnostic.Kind.ERROR) {
                    failed = true;
                    out.println("error\t" + (d.getSource() == null ? "-" : d.getSource().getName()) + "\t" + d.getLineNumber() + "\t"
                            + d.getCode());
                }
            }
            if (failed) {
                for (var unit : units) out.println("file\t" + unit.getSourceFile().getName() + "\trejected");
                return;
            }
            Map<Element, Place> places = new IdentityHashMap<>();
            Map<Element, TreePath> paths = new IdentityHashMap<>();
            for (var unit : units) new Declarations(trees, unit, places, paths).scan(new TreePath(unit), null);
            for (var unit : units) {
                out.println("file\t" + unit.getSourceFile().getName() + "\taccepted");
                var uses = new Uses(trees, unit, places, paths, types);
                uses.scan(new TreePath(unit), null);
                uses.lines.forEach(out::println);
            }
        }
    }

    private static class Base extends TreePathScanner<Void, Void> {
        final Trees trees;
        final SourcePositions positions;
        final CompilationUnitTree unit;
        final Map<Element, Place> places;

        Base(Trees trees, CompilationUnitTree unit, Map<Element, Place> places) {
            this.trees = trees;
            this.positions = trees.getSourcePositions();
            this.unit = unit;
            this.places = places;
        }

        long end(Tree tree) {
            return positions.getEndPosition(unit, tree);
        }

        static long pos(Tree tree) {
            return ((JCTree) tree).pos;
        }
    }

    private static final class Declarations extends Base {
        final Map<Element, TreePath> paths;

        Declarations(Trees trees, CompilationUnitTree unit, Map<Element, Place> places, Map<Element, TreePath> paths) {
            super(trees, unit, places);
            this.paths = paths;
        }

        @Override
        public Void scan(Tree tree, Void unused) {
            if (tree == null) return null;
            var path = getCurrentPath() == null || getCurrentPath().getLeaf() == tree ? getCurrentPath() : new TreePath(getCurrentPath(), tree);
            if (tree instanceof ClassTree) {
                put(trees.getElement(path), end(tree), path);
            } else if (tree instanceof VariableTree || tree instanceof MethodTree || tree instanceof TypeParameterTree) {
                put(trees.getElement(path), pos(tree), path);
            }
            return super.scan(tree, unused);
        }

        /** Not the constructor that javac makes for an anonymous class: its type variables are the same elements as those
            of the constructor that it calls. */
        @Override
        public Void visitMethod(MethodTree tree, Void unused) {
            return trees.getElement(getCurrentPath()) instanceof Symbol.MethodSymbol m && (m.flags() & Flags.ANONCONSTR) != 0
                    ? null : super.visitMethod(tree, unused);
        }

        private void put(Element element, long position, TreePath path) {
            if (element != null && places.putIfAbsent(element, new Place(unit, position)) == null) paths.put(element, path);
        }
    }

    private static final class Uses extends Base {
        final TreeSet<String> lines = new TreeSet<>();
        final Types types;
        final Map<Element, TreePath> paths;
        private final Set<Tree> asking = Collections.newSetFromMap(new IdentityHashMap<>());
        /** The nodes that are both behind a {@code new} and in the header of its anonymous class. */
        private final Set<Tree> shared = Collections.newSetFromMap(new IdentityHashMap<>());
        private Side side = Side.NONE;

        /** Where the walk is: in the type of an anonymous class, but not in an annotation of it, or elsewhere. */
        private enum Side { NONE, NEW, CLASS }

        Uses(Trees trees, CompilationUnitTree unit, Map<Element, Place> places, Map<Element, TreePath> paths, Types types) {
            super(trees, unit, places);
            this.paths = paths;
            this.types = types;
        }

        private boolean here(Element element) {
            var place = places.get(element);
            return place != null && place.unit == unit;
        }

        /** Has the class a supertype, however far up, that this file does not declare or whose own name is not certain? */
        private boolean open(Symbol.ClassSymbol type, Set<Element> seen) {
            if (!here(type)) return true;
            if (!seen.add(type)) return false;
            var path = paths.get(type);
            var tree = (JCTree.JCClassDecl) path.getLeaf();
            var written = new ArrayList<JCTree>(tree.implementing);
            if (tree.extending != null) written.add(tree.extending);
            for (var parent : written) {
                if (!(parent.type.tsym instanceof Symbol.ClassSymbol c) || open(c, seen)) return true;
                JCTree head = parent;
                var at = new TreePath(path, parent);
                while (!(head instanceof JCTree.JCIdent)) {
                    head = switch (head) {
                        case JCTree.JCTypeApply t -> t.clazz;
                        case JCTree.JCFieldAccess t -> t.selected;
                        case JCTree.JCAnnotatedType t -> t.underlyingType;
                        default -> null;
                    };
                    if (head == null) return true;
                    at = new TreePath(at, head);
                }
                if (((JCTree.JCIdent) head).sym.kind == Kinds.Kind.PCK) return true;     // a type of this name, in another file, would hide it
                if (asking.add(head)) {
                    boolean hidden = here(((JCTree.JCIdent) head).sym) && between(((JCTree.JCIdent) head).sym, at);
                    asking.remove(head);
                    if (hidden) return true;
                }
            }
            return false;
        }

        /** Is there a type with an open supertype between a use and its declaration in this file (the last included when
            the member is inherited)?  Not asked of the class whose header the use is in: it does not see its members. */
        private boolean between(Symbol symbol, TreePath path) {
            // C.x: the members of C are asked, whatever stands around the use
            if (path.getLeaf() instanceof JCTree.JCFieldAccess select && TreeInfo.symbol(select.selected) instanceof Symbol.ClassSymbol type) {
                return symbol.owner != type && open(type, new HashSet<>());
            }
            Set<Tree> around = Collections.newSetFromMap(new IdentityHashMap<>());
            boolean member = symbol.owner.kind == Kinds.Kind.TYP && !(symbol instanceof Symbol.TypeVariableSymbol);
            for (var p = paths.get(symbol).getParentPath(); p != null; p = p.getParentPath()) around.add(p.getLeaf());
            boolean imported = member;          // by a static import of this file: found behind every class
            for (var p = path; p != null; p = p.getParentPath()) {
                if (p.getLeaf() instanceof JCTree.JCClassDecl type && symbol.isMemberOf(type.sym, types)) imported = false;
            }
            Tree from = path.getLeaf();
            TreePath head = null;                   // the class whose header the use is in, until the class around it
            for (path = path.getParentPath(); path != null; from = path.getLeaf(), path = path.getParentPath()) {
                if (!(path.getLeaf() instanceof JCTree.JCClassDecl type)) continue;
                if (head != null && !member && !before(symbol, head, type) && open(type.sym, new HashSet<>())) return true;
                head = type.defs.contains(from) || symbol.owner == type.sym ? null : path;
                if (symbol.owner == type.sym) return false;
                boolean body = type.defs.contains(from);
                boolean last = member && body && symbol.isMemberOf(type.sym, types);
                if (!last && !imported && around.contains(type)) return false;
                if (body && open(type.sym, new HashSet<>())) return true;
                if (last) return false;
            }
            return false;
        }

        /** Can a field come before a type of the same name where both are possible ({@code T.x}, {@code C.T.x})?  Javac asks
            the class {@code C}, or all classes around the use (not those whose header it is in), for a field first. */
        private boolean mayBeField(TreePath path) {
            if (path.getLeaf() instanceof JCTree.JCFieldAccess select) {
                return !(TreeInfo.symbol(select.selected) instanceof Symbol.ClassSymbol type) || open(type, new HashSet<>());
            }
            Tree from = path.getLeaf();
            for (path = path.getParentPath(); path != null; from = path.getLeaf(), path = path.getParentPath()) {
                if (path.getLeaf() instanceof JCTree.JCClassDecl type && type.defs.contains(from) && open(type.sym, new HashSet<>())) return true;
            }
            return false;
        }

        /** Does the header of a class see a type variable or a local declaration before the members of the class around it? */
        private boolean before(Symbol symbol, TreePath head, JCTree.JCClassDecl around) {
            Tree near = head.getParentPath().getLeaf();
            if (near == around) return symbol.owner == around.sym && around.sym.isDirectlyOrIndirectlyLocal();
            return paths.get(symbol).getParentPath().getLeaf() == near;
        }

        private static Tree body(TreePath path) {
            for (path = path.getParentPath(); path != null; path = path.getParentPath()) {
                var tree = path.getLeaf();
                if (tree instanceof MethodTree || tree instanceof LambdaExpressionTree || tree instanceof ClassTree) return tree;
            }
            return null;
        }

        private String access() {
            var path = getCurrentPath();
            while (path.getParentPath().getLeaf() instanceof ParenthesizedTree) path = path.getParentPath();
            Tree tree = path.getLeaf();
            return switch (path.getParentPath().getLeaf()) {
                case AssignmentTree a when a.getVariable() == tree -> "write";
                case CompoundAssignmentTree a when a.getVariable() == tree -> "readwrite";
                case UnaryTree u when switch (u.getKind()) {
                    case PREFIX_INCREMENT, PREFIX_DECREMENT, POSTFIX_INCREMENT, POSTFIX_DECREMENT -> true;
                    default -> false;
                } -> "readwrite";
                default -> "read";
            };
        }

        private void more(long end, Element element) {
            if (!(element instanceof Symbol symbol)) return;
            boolean variable = symbol.kind == Kinds.Kind.VAR;
            if (!variable && (symbol.kind != Kinds.Kind.TYP || !here(symbol))) return;
            String owner = "-";
            if (variable && here(symbol) && symbol.owner.kind != Kinds.Kind.TYP) {
                boolean other = body(paths.get(symbol)) != body(getCurrentPath());
                owner = other ? "closure" : "own";
                if (other) lines.add("c\t" + places.get(symbol).position + "\t" + symbol.getKind());
            }
            lines.add("a\t" + end + "\t" + (variable ? access() : "-") + "\t" + owner + "\t"
                    + (!here(symbol) ? "-" : between(symbol, getCurrentPath()) ? "open"
                    : variable || mayBeField(getCurrentPath()) ? "closed" : "known"));
        }

        private static String written(Tree tree) {
            return tree == null ? "-" : tree.toString().replaceAll("\\s+", "");
        }

        private String declared(VariableTree tree) {
            return switch (getCurrentPath().getParentPath().getLeaf()) {
                case ForLoopTree f when f.getInitializer().contains(tree) -> "for";
                case EnhancedForLoopTree f when f.getVariable() == tree -> "for-each";
                case LambdaExpressionTree f when f.getParameters().contains(tree) -> "lambda-param";
                case MethodTree f when f.getParameters().contains(tree) -> "param";
                case TryTree f when f.getResources().contains(tree) -> "resource";
                case CatchTree f -> "catch";
                case BindingPatternTree f -> "pattern";
                case ClassTree f -> "field";
                default -> "local";
            };
        }

        /** The innermost class around the use that has the field as a member. */
        private String receiver(Tree tree, Element element) {
            if (!(tree instanceof IdentifierTree) || !(element instanceof Symbol.VarSymbol v) || v.getKind() != ElementKind.FIELD
                    || v.isStatic()) return "";
            for (var path = getCurrentPath(); path != null; path = path.getParentPath()) {
                if (path.getLeaf() instanceof ClassTree && trees.getElement(path) instanceof Symbol.ClassSymbol c && v.isMemberOf(c, types)) {
                    return "\t" + ref(c);
                }
            }
            return "\t-";
        }

        private String ref(Element element) {
            if (element == null) return "-";
            var place = places.get(element);
            if (place != null) {
                return place.unit == unit ? "=" + place.position : "@" + place.unit.getSourceFile().getName() + ":" + place.position;
            }
            return "~" + switch (element) {
                case VariableElement v when v.getEnclosingElement() instanceof TypeElement t -> t.getQualifiedName() + "." + v.getSimpleName();
                case Symbol.MethodSymbol m when m.getEnclosingElement() instanceof TypeElement t -> t.getQualifiedName() + "." + m;
                default -> element.toString();
            };
        }

        private static String type(TypeMirror type, Uses uses) {
            return type instanceof DeclaredType d ? uses.ref(d.asElement()) : String.valueOf(type);
        }

        private static Set<Tree> nodes(List<? extends Tree> trees) {
            Set<Tree> found = Collections.newSetFromMap(new IdentityHashMap<>());
            new TreeScanner<Void, Void>() {
                @Override
                public Void scan(Tree tree, Void unused) {
                    if (tree != null) found.add(tree);
                    return super.scan(tree, unused);
                }
            }.scan(trees, null);
            return found;
        }

        private void scanAs(Side where, Tree tree) {
            Side before = side;
            side = where;
            scan(tree, null);
            side = before;
        }

        private static List<Tree> parents(ClassTree tree) {
            var out = new ArrayList<Tree>(tree.getImplementsClause());
            if (tree.getExtendsClause() != null) out.add(tree.getExtendsClause());
            return out;
        }

        @Override
        public Void visitNewClass(NewClassTree tree, Void unused) {
            if (tree.getClassBody() == null) return super.visitNewClass(tree, unused);
            var both = nodes(List.of(tree.getIdentifier()));
            both.retainAll(nodes(parents(tree.getClassBody())));
            shared.addAll(both);
            scan(tree.getEnclosingExpression(), null);
            scanAs(Side.NEW, tree.getIdentifier());
            scan(tree.getTypeArguments(), null);
            scan(tree.getArguments(), null);
            return scan(tree.getClassBody(), null);
        }

        @Override
        public Void visitAnnotation(AnnotationTree tree, Void unused) {
            Side where = shared.contains(tree) ? side : Side.NONE;
            if (where != Side.CLASS) scanAs(Side.NONE, tree.getAnnotationType());
            if (where != Side.NEW) {
                for (var argument : tree.getArguments()) scanAs(Side.NONE, argument);
            }
            return null;
        }

        private void use(Tree tree, CharSequence name, Element element) {
            if (side == Side.CLASS && shared.contains(tree)) return;
            long end = end(tree);
            if (end < 0 || positions.getStartPosition(unit, tree) < 0) return;
            // behind a `var` in its own initializer javac has no type and says nothing (spec section 6.2)
            if (element instanceof Symbol s && s.kind == Kinds.Kind.ERR) element = null;
            var kind = element == null ? "-" : element.getKind().toString();
            if ((name.toString().equals("this") || name.toString().equals("super")) && !kind.equals("CONSTRUCTOR")) {
                lines.add("o\t" + end + "\t" + name + "\t" + (element == null ? "-" : ref(element.getEnclosingElement()))
                        + (name.toString().equals("this") ? "\t" + type(trees.getTypeMirror(getCurrentPath()), this) : "\t-"));
            } else {
                lines.add("n\t" + end + "\t" + name + "\t" + kind + "\t" + ref(element) + receiver(tree, element));
                more(end, element);
            }
        }

        private static String constant(Object value) {
            if (value == null) return "-";
            var text = new StringBuilder(value.getClass().getSimpleName()).append(' ');
            for (char c : value.toString().toCharArray()) {
                if (c > ' ' && c < 127 && c != '\\') text.append(c);
                else text.append(String.format("\\u%04x", (int) c));
            }
            return text.toString();
        }

        /** The labelled statement a jump leads to, by the names of the labels around it; checked against javac's own target. */
        private void jump(Tree tree, CharSequence label, JCTree target) {
            for (var path = getCurrentPath(); path != null; path = path.getParentPath()) {
                if (path.getLeaf() instanceof LabeledStatementTree labeled && labeled.getLabel().contentEquals(label)) {
                    Tree inner = labeled;
                    if (tree instanceof ContinueTree) {
                        while (inner instanceof LabeledStatementTree l) inner = l.getStatement();
                    }
                    if (inner != target) throw new IllegalStateException("label " + label + ": javac jumps elsewhere");
                    lines.add("j\t" + positions.getStartPosition(unit, tree) + "\t" + positions.getStartPosition(unit, labeled));
                    return;
                }
            }
            throw new IllegalStateException("no label " + label);
        }

        @Override
        public Void visitIdentifier(IdentifierTree tree, Void unused) {
            use(tree, tree.getName(), trees.getElement(getCurrentPath()));
            return super.visitIdentifier(tree, unused);
        }

        @Override
        public Void visitMemberSelect(MemberSelectTree tree, Void unused) {
            use(tree, tree.getIdentifier(), trees.getElement(getCurrentPath()));
            return super.visitMemberSelect(tree, unused);
        }

        @Override
        public Void visitMemberReference(MemberReferenceTree tree, Void unused) {
            use(tree, tree.getName(), trees.getElement(getCurrentPath()));
            return super.visitMemberReference(tree, unused);
        }

        @Override
        public Void visitBreak(BreakTree tree, Void unused) {
            if (tree.getLabel() != null) jump(tree, tree.getLabel(), ((JCTree.JCBreak) tree).target);
            return super.visitBreak(tree, unused);
        }

        @Override
        public Void visitContinue(ContinueTree tree, Void unused) {
            if (tree.getLabel() != null) jump(tree, tree.getLabel(), ((JCTree.JCContinue) tree).target);
            return super.visitContinue(tree, unused);
        }

        @Override
        public Void visitVariable(VariableTree tree, Void unused) {
            if (trees.getElement(getCurrentPath()) instanceof Symbol.VarSymbol v && positions.getStartPosition(unit, tree) >= 0) {
                String flags = (v.isStatic() ? "s" : "") + ((v.flags() & Flags.FINAL) != 0 ? "f" : "")
                        + ((v.flags() & Flags.EFFECTIVELY_FINAL) != 0 ? "e" : "");
                lines.add("v\t" + pos(tree) + "\t" + tree.getName() + "\t" + v.getKind() + "\t" + (flags.isEmpty() ? "-" : flags) + "\t"
                        + constant(v.getConstantValue()) + "\t" + declared(tree) + "\t"
                        + (((JCTree.JCVariableDecl) tree).declaredUsingVar() ? "var"
                                : tree.getType() == null || positions.getStartPosition(unit, tree.getType()) < 0 ? "-" : written(tree.getType()))
                        + "\t" + ((v.flags() & Flags.VARARGS) != 0));
            }
            return super.visitVariable(tree, unused);
        }

        @Override
        public Void visitClass(ClassTree tree, Void unused) {
            var element = trees.getElement(getCurrentPath());
            if (element instanceof Symbol.ClassSymbol c) {
                String nesting = c.isAnonymous() ? "anonymous" : switch (c.owner.kind) {
                    case PCK -> "top";
                    case TYP -> "member";
                    default -> "local";
                };
                lines.add("t\t" + end(tree) + "\t" + c.getKind() + "\t" + c.flatName() + "\t" + nesting + "\t"
                        + (c.getQualifiedName().isEmpty() ? "-" : c.getQualifiedName()));
            }
            if (!(getCurrentPath().getParentPath().getLeaf() instanceof NewClassTree)) return super.visitClass(tree, unused);
            scan(tree.getModifiers(), null);
            for (var parent : parents(tree)) scanAs(Side.CLASS, parent);
            return scan(tree.getMembers(), null);
        }

        @Override
        public Void visitTypeParameter(TypeParameterTree tree, Void unused) {
            lines.add("p\t" + pos(tree) + "\t" + tree.getName());
            return super.visitTypeParameter(tree, unused);
        }

        private static String list(List<? extends Tree> types) {
            return types.isEmpty() ? "-" : String.join(",", types.stream().map(Uses::written).toList());
        }

        @Override
        public Void visitLambdaExpression(LambdaExpressionTree tree, Void unused) {
            lines.add("l\t" + positions.getStartPosition(unit, tree) + "\t" + end(tree));
            return super.visitLambdaExpression(tree, unused);
        }

        @Override
        public Void visitMethod(MethodTree tree, Void unused) {
            var element = trees.getElement(getCurrentPath());
            // constructors and record members nobody wrote; their trees have the positions of what they come from
            if (end(tree) < 0 || element instanceof Symbol.MethodSymbol m
                    && (m.flags() & (Flags.GENERATEDCONSTR | Flags.ANONCONSTR | Flags.GENERATED_MEMBER)) != 0) return null;
            if (element instanceof Symbol.MethodSymbol m) {
                lines.add("m\t" + pos(tree) + "\t" + element.getSimpleName() + "\t" + element.getKind() + "\t" + m.isStatic() + "\t"
                        + (tree.getBody() != null) + "\t" + m.isVarArgs() + "\t" + list(tree.getThrows()) + "\t" + written(tree.getReturnType())
                        + "\t" + list(tree.getParameters().stream().map(VariableTree::getType).toList()));
            }
            return super.visitMethod(tree, unused);
        }
    }
}
