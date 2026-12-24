import com.sun.source.tree.BreakTree;
import com.sun.source.tree.ClassTree;
import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.ContinueTree;
import com.sun.source.tree.IdentifierTree;
import com.sun.source.tree.LabeledStatementTree;
import com.sun.source.tree.MemberReferenceTree;
import com.sun.source.tree.MemberSelectTree;
import com.sun.source.tree.MethodTree;
import com.sun.source.tree.Tree;
import com.sun.source.tree.TypeParameterTree;
import com.sun.source.tree.VariableTree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.SourcePositions;
import com.sun.source.util.TreePath;
import com.sun.source.util.TreePathScanner;
import com.sun.source.util.Trees;
import com.sun.tools.javac.api.BasicJavacTask;
import com.sun.tools.javac.code.Flags;
import com.sun.tools.javac.code.Symbol;
import com.sun.tools.javac.code.Types;
import com.sun.tools.javac.tree.JCTree;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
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
 * {@code --separate}: one compilation per file (the cases).  {@code @LIST} as a file name reads the names from a file.
 * Run with {@code --add-exports} of com.sun.tools.javac.{api,code,tree,util} of jdk.compiler: "effectively final" and the
 * position {@code JCTree.pos} are not in the public API.
 *
 * <p>Output, tab separated.  {@code error PATH LINE CODE} for the errors, then per file {@code file PATH accepted}
 * ({@code rejected}: the file or the whole compilation has an error; nothing follows), then sorted lines without duplicates:
 *
 * <pre>
 * n END NAME KIND REF [CLASS]   a use: IDENTIFIER, the last name of a MEMBER_SELECT or MEMBER_REFERENCE; END: where it ends;
 *                         CLASS: for the simple name of an instance field, the class whose instance has it
 * o END this|super REF    `this` / `super` (not the constructor call): the class of the symbol; for `this` + its type
 * v POS NAME KIND FLAGS CONSTANT   a declared variable; FLAGS of s (static) f (final) e (effectively final)
 * t END KIND NAME         a declared type
 * p POS NAME              a type variable
 * m POS NAME KIND         a method or constructor that is written
 * j START TARGET          a labelled break / continue: the position of the labelled statement
 * </pre>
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
                    run(options, List.of(name), out);
                } catch (RuntimeException crash) {      // javac itself fails on some programs (java_scope_fuzz.py)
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
            for (var unit : units) new Declarations(trees, unit, places).scan(new TreePath(unit), null);
            for (var unit : units) {
                out.println("file\t" + unit.getSourceFile().getName() + "\taccepted");
                var uses = new Uses(trees, unit, places, types);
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
        Declarations(Trees trees, CompilationUnitTree unit, Map<Element, Place> places) {
            super(trees, unit, places);
        }

        @Override
        public Void scan(Tree tree, Void unused) {
            if (tree == null) return null;
            var path = getCurrentPath() == null || getCurrentPath().getLeaf() == tree ? getCurrentPath() : new TreePath(getCurrentPath(), tree);
            if (tree instanceof ClassTree) {
                put(trees.getElement(path), end(tree));
            } else if (tree instanceof VariableTree || tree instanceof MethodTree || tree instanceof TypeParameterTree) {
                put(trees.getElement(path), pos(tree));
            }
            return super.scan(tree, unused);
        }

        private void put(Element element, long position) {
            if (element != null) places.putIfAbsent(element, new Place(unit, position));
        }
    }

    private static final class Uses extends Base {
        final TreeSet<String> lines = new TreeSet<>();
        final Types types;

        Uses(Trees trees, CompilationUnitTree unit, Map<Element, Place> places, Types types) {
            super(trees, unit, places);
            this.types = types;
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
                case Symbol.MethodSymbol m -> ((TypeElement) m.getEnclosingElement()).getQualifiedName() + "." + m;
                default -> element.toString();
            };
        }

        private static String type(TypeMirror type, Uses uses) {
            return type instanceof DeclaredType d ? uses.ref(d.asElement()) : String.valueOf(type);
        }

        private void use(Tree tree, CharSequence name, Element element) {
            long end = end(tree);
            if (end < 0 || positions.getStartPosition(unit, tree) < 0) return;
            var kind = element == null ? "-" : element.getKind().toString();
            if ((name.toString().equals("this") || name.toString().equals("super")) && !kind.equals("CONSTRUCTOR")) {
                lines.add("o\t" + end + "\t" + name + "\t" + (element == null ? "-" : ref(element.getEnclosingElement()))
                        + (name.toString().equals("this") ? "\t" + type(trees.getTypeMirror(getCurrentPath()), this) : "\t-"));
            } else {
                lines.add("n\t" + end + "\t" + name + "\t" + kind + "\t" + ref(element) + receiver(tree, element));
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
                        + constant(v.getConstantValue()));
            }
            return super.visitVariable(tree, unused);
        }

        @Override
        public Void visitClass(ClassTree tree, Void unused) {
            var element = trees.getElement(getCurrentPath());
            if (element != null) {
                lines.add("t\t" + end(tree) + "\t" + element.getKind() + "\t" + ((Symbol.ClassSymbol) element).flatName());
            }
            return super.visitClass(tree, unused);
        }

        @Override
        public Void visitTypeParameter(TypeParameterTree tree, Void unused) {
            lines.add("p\t" + pos(tree) + "\t" + tree.getName());
            return super.visitTypeParameter(tree, unused);
        }

        @Override
        public Void visitMethod(MethodTree tree, Void unused) {
            var element = trees.getElement(getCurrentPath());
            // constructors and record members nobody wrote; their trees have the positions of what they come from
            if (end(tree) < 0 || element instanceof Symbol.MethodSymbol m
                    && (m.flags() & (Flags.GENERATEDCONSTR | Flags.ANONCONSTR | Flags.GENERATED_MEMBER)) != 0) return null;
            if (element != null) lines.add("m\t" + pos(tree) + "\t" + element.getSimpleName() + "\t" + element.getKind());
            return super.visitMethod(tree, unused);
        }
    }
}
