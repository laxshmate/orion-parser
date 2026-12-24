import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.LineMap;
import com.sun.source.tree.Tree;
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
            for (String name : args) {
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
                        new Printer(unit, positions, out).scan(unit, null);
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
        private int depth;

        Printer(CompilationUnitTree unit, SourcePositions positions, PrintStream out) {
            this.unit = unit;
            this.positions = positions;
            this.lines = unit.getLineMap();
            this.out = out;
        }

        private String place(long offset) {
            return offset < 0 ? "-" : lines.getLineNumber(offset) + ":" + lines.getColumnNumber(offset);
        }

        private static String number(long offset) {
            return offset < 0 ? "-" : Long.toString(offset);
        }

        @Override
        public Void scan(Tree tree, Void unused) {
            if (tree == null) return null;
            long start = positions.getStartPosition(unit, tree);
            long end = positions.getEndPosition(unit, tree);
            out.println(depth + "\t" + tree.getKind() + "\t" + number(start) + "\t" + number(end)
                    + "\t" + place(start) + "\t" + place(end));
            depth++;
            super.scan(tree, unused);
            depth--;
            return null;
        }
    }
}
