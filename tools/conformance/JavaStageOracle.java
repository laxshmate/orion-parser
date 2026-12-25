import com.sun.source.util.JavacTask;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.List;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaFileObject;
import javax.tools.ToolProvider;

/**
 * Which stage of javac (Java SE 21) rejects a file: per argument {@code file PATH parse|attribute|- CODE}, the stage of
 * the first error (JavacTask.parse, then JavacTask.analyze) and its diagnostic code, "-" when javac accepts the file,
 * "crash" when it fails itself.
 */
class JavaStageOracle {
    public static void main(String[] args) throws Exception {
        var version = Runtime.version();
        if (!version.version().equals(List.of(21, 0, 2)) || version.build().orElse(-1) != 13) {
            throw new IllegalStateException("Expected OpenJDK 21.0.2+13, found " + version);
        }
        var compiler = ToolProvider.getSystemJavaCompiler();
        try (var files = compiler.getStandardFileManager(null, null, StandardCharsets.UTF_8)) {
            for (String name : args) {
                var diagnostics = new DiagnosticCollector<JavaFileObject>();
                var task = (JavacTask) compiler.getTask(null, files, diagnostics, List.of("--release", "21", "-proc:none"),
                        null, files.getJavaFileObjects(Path.of(name)));
                task.parse();
                String stage = "parse", code = first(diagnostics);
                if (code == null) {
                    stage = "attribute";
                    try {
                        task.analyze();
                        code = first(diagnostics);
                    } catch (RuntimeException | AssertionError crash) {      // of javac itself
                        code = "crash";
                    }
                }
                System.out.println("file\t" + name + "\t" + (code == null ? "-\t-" : stage + "\t" + code));
            }
        }
    }

    private static String first(DiagnosticCollector<JavaFileObject> diagnostics) {
        return diagnostics.getDiagnostics().stream().filter(d -> d.getKind() == Diagnostic.Kind.ERROR)
                .map(Diagnostic::getCode).findFirst().orElse(null);
    }
}
