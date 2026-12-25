import com.sun.source.tree.ClassTree;
import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.LabeledStatementTree;
import com.sun.source.tree.LineMap;
import com.sun.source.tree.MethodTree;
import com.sun.source.tree.Tree;
import com.sun.source.tree.TypeParameterTree;
import com.sun.source.tree.VariableTree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.SourcePositions;
import com.sun.source.util.TreeScanner;
import com.sun.source.util.Trees;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.List;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaFileObject;
import javax.tools.ToolProvider;

/**
 * Position reference for Java SE 21: every node of javac's parse tree (JavacTask.parse, no attribution) with the
 * range Trees.getSourcePositions() gives it.
 *
 * <p>String folding is turned off: by default javac's parser joins adjacent string literals of a {@code +} chain into one
 * STRING_LITERAL node.
 *
 * <p>Output, tab separated, one block per file: {@code file PATH accepted|rejected}, then per node in pre-order
 * {@code depth kind start end line:column line:column}.  Offsets are UTF-16 code units of the file as written
 * (before Unicode escapes are translated), the end is exclusive, -1 (printed "-") means javac records no position;
 * columns are javac's (1-based, tabs expanded to 8).  Rejected files list their diagnostics
 * {@code error code line column}.
 *
 * <p>{@code --names} as the first argument (run with {@code --add-exports jdk.compiler/com.sun.tools.javac.tree=ALL-UNNAMED
 * --add-exports jdk.compiler/com.sun.tools.javac.parser=ALL-UNNAMED}) adds three columns per node: the preferred
 * position {@code JCTree.pos} (the name of a variable, method or type parameter, the keyword of a class), the name of
 * a class, method, variable, type parameter or label, and the documentation comment: "-" for none, else its range
 * {@code start:end} (this needs {@code --add-opens jdk.compiler/com.sun.tools.javac.parser=ALL-UNNAMED}).
 */
class JavaPositionOracle {
    public static void main(String[] args) throws Exception {
        var version = Runtime.version();
        if (!version.version().equals(List.of(21, 0, 2)) || version.build().orElse(-1) != 13) {
            throw new IllegalStateException("Expected OpenJDK 21.0.2+13, found " + version);
        }
        var compiler = ToolProvider.getSystemJavaCompiler();
        var out = new PrintStream(System.out, false, StandardCharsets.UTF_8);
        try (var files = compiler.getStandardFileManager(null, null, StandardCharsets.UTF_8)) {
            boolean names = args.length > 0 && args[0].equals("--names");
            for (String name : names ? List.of(args).subList(1, args.length) : List.of(args)) {
                var diagnostics = new DiagnosticCollector<JavaFileObject>();
                var task = (JavacTask) compiler.getTask(null, files, diagnostics,
                        List.of("--release", "21", "-proc:none", "-XDallowStringFolding=false"), null, files.getJavaFileObjects(Path.of(name)));
                // Created before parsing: javac records end positions only when asked for them up front.
                var positions = Trees.instance(task).getSourcePositions();
                var units = task.parse();
                var errors = diagnostics.getDiagnostics().stream()
                        .filter(d -> d.getKind() == Diagnostic.Kind.ERROR).toList();
                out.println("file\t" + name + "\t" + (errors.isEmpty() ? "accepted" : "rejected"));
                for (var d : errors) {
                    out.println("error\t" + d.getCode() + "\t" + d.getLineNumber() + "\t" + d.getColumnNumber());
                }
                if (errors.isEmpty()) {
                    for (var unit : units) {
                        new Printer(unit, positions, out, names).scan(unit, null);
                    }
                }
            }
        }
        out.flush();
    }

    private static final class Printer extends TreeScanner<Void, Void> {
        private final CompilationUnitTree unit;
        private final SourcePositions positions;
        private final LineMap lines;
        private final PrintStream out;
        private final boolean names;
        private int depth;

        Printer(CompilationUnitTree unit, SourcePositions positions, PrintStream out, boolean names) {
            this.names = names;
            this.unit = unit;
            this.positions = positions;
            this.lines = unit.getLineMap();
            this.out = out;
        }

        private String place(long offset) {
            if (offset == 0) return "1:1";      // the line map of an empty file has no line
            return offset < 0 ? "-" : lines.getLineNumber(offset) + ":" + lines.getColumnNumber(offset);
        }

        private static String number(long offset) {
            return offset < 0 ? "-" : Long.toString(offset);
        }

        /** A private field of the reader every comment is. */
        private static int field(Object comment, String name) throws ReflectiveOperationException {
            var field = Class.forName("com.sun.tools.javac.parser.UnicodeReader").getDeclaredField(name);
            field.setAccessible(true);
            return field.getInt(comment);
        }

        /** The compiler's own classes, by reflection so that the file compiles without --add-exports. */
        private String extra(Tree tree) {
            try {
                Object pos = tree.getClass().getField("pos").get(tree);
                String name = switch (tree) {
                    case ClassTree t -> t.getSimpleName().toString();
                    case MethodTree t -> t.getName().toString();
                    case VariableTree t -> t.getName() == null ? "" : t.getName().toString();
                    case TypeParameterTree t -> t.getName().toString();
                    case LabeledStatementTree t -> t.getLabel().toString();
                    default -> "";
                };
                Object table = unit.getClass().getField("docComments").get(unit);
                String doc = "-";
                if (table != null) {
                    var type = Class.forName("com.sun.tools.javac.tree.DocCommentTable");
                    var node = Class.forName("com.sun.tools.javac.tree.JCTree");
                    Object comment = type.getMethod("getComment", node).invoke(table, tree);
                    if (comment != null) {
                        var kind = Class.forName("com.sun.tools.javac.parser.Tokens$Comment");
                        doc = field(comment, "offset") + ":" + (field(comment, "offset") + field(comment, "length"));
                    }
                }
                return "\t" + pos + "\t" + name + "\t" + doc;
            } catch (ReflectiveOperationException error) {
                throw new IllegalStateException(error);
            }
        }

        @Override
        public Void scan(Tree tree, Void unused) {
            if (tree == null) return null;
            long start = positions.getStartPosition(unit, tree);
            long end = positions.getEndPosition(unit, tree);
            out.println(depth + "\t" + tree.getKind() + "\t" + number(start) + "\t" + number(end)
                    + "\t" + place(start) + "\t" + place(end) + (names ? extra(tree) : ""));
            depth++;
            super.scan(tree, unused);
            depth--;
            return null;
        }
    }
}
