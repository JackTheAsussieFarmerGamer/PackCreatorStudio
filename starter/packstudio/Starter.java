package packstudio;

import java.io.IOException;
import java.io.InputStream;
import java.lang.management.ManagementFactory;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import java.util.zip.ZipInputStream;

/**
 * The program inside every exported server.jar. On the first start it downloads the mods, installs
 * the loader and gets the right Java. After that it only starts the server.
 *
 * setup.txt says what to do, one step per line with tabs between values. files/ holds the pack's own
 * files. Both are written by crates/core/src/export.rs. This must keep working on Java 8, with nothing
 * but the standard library. Run starter/build.sh after changing it.
 */
public final class Starter {
    private static final Path ROOT = Paths.get("").toAbsolutePath();
    private static final Path OWN = ROOT.resolve(".packstudio");
    /** Many hosting containers do not use UTF-8, and Java then cannot open files named in, say, Chinese. */
    private static final boolean UTF8 = "UTF-8".equalsIgnoreCase(System.getProperty("sun.jnu.encoding"));
    private static final String SETUP_ONLY = "--packstudio-setup";
    private static final boolean WINDOWS = System.getProperty("os.name").toLowerCase().contains("win");

    private final List<String[]> setup = new ArrayList<>();
    private final Path jar;

    private Starter(Path jar) {
        this.jar = jar;
    }

    public static void main(String[] args) {
        try {
            Path jar = Paths.get(Starter.class.getProtectionDomain().getCodeSource().getLocation().toURI());
            System.exit(new Starter(jar).run(args));
        } catch (Problem problem) {
            System.err.println("\nThe server could not be set up.\n" + problem.getMessage() + "\nStart it again to carry on from here.");
            System.exit(1);
        } catch (Exception error) {
            error.printStackTrace();
            System.err.println("\nThe server could not be set up. Start it again to carry on from here.");
            System.exit(1);
        }
    }

    /** Something that went wrong in a way people can understand without a stack trace. */
    private static final class Problem extends RuntimeException {
        Problem(String message) {
            super(message);
        }
    }

    private static void say(String text) {
        System.out.println("[Pack Creator Studio] " + text);
    }

    private int run(String[] args) throws Exception {
        boolean setupOnly = args.length == 1 && args[0].equals(SETUP_ONLY);
        Files.createDirectories(OWN);
        try (ZipFile zip = new ZipFile(jar.toFile())) {
            for (String line : new String(read(zip.getInputStream(zip.getEntry("setup.txt"))), StandardCharsets.UTF_8).split("\n")) {
                if (!line.isEmpty()) setup.add(line.split("\t", -1));
            }
            // The contents of this jar say whether it is the one that was set up last time.
            long id = 17;
            for (ZipEntry entry : Collections.list(zip.entries())) id = id * 31 + entry.getName().hashCode() * 7L + entry.getCrc();
            if (!saved("pack").equals(Long.toString(id))) {
                if (!UTF8 && !WINDOWS && !setupOnly) {
                    // Programs started from here do get UTF-8, so let another copy of this one do it.
                    int code = run(Arrays.asList(ownJava(), "-jar", jar.toString(), SETUP_ONLY));
                    if (code != 0) return code;
                } else {
                    say("Setting up " + value("name") + ". This takes a few minutes the first time.");
                    unpack(zip);
                    getMods();
                    save("pack", Long.toString(id));
                }
            }
        }
        if (setupOnly) return 0;
        int wanted = Integer.parseInt(value("java"));
        installLoader();
        List<String> missing = new ArrayList<>();
        for (String[] line : all("missing")) missing.add("  " + line[1] + "  " + line[2]);
        if (!missing.isEmpty()) say("If you have not yet, put these in the mods folder yourself:\n" + String.join("\n", missing));
        return start(java(wanted), wanted == runningJava(), args);
    }

    // ---- setup.txt

    private List<String[]> all(String kind) {
        List<String[]> found = new ArrayList<>();
        for (String[] line : setup) if (line[0].equals(kind)) found.add(line);
        return found;
    }

    private String value(String kind) {
        return all(kind).get(0)[1];
    }

    private static String saved(String name) throws IOException {
        Path file = OWN.resolve(name);
        return Files.exists(file) ? new String(Files.readAllBytes(file), StandardCharsets.UTF_8) : "";
    }

    private static void save(String name, String text) throws IOException {
        Files.write(OWN.resolve(name), text.getBytes(StandardCharsets.UTF_8));
    }

    /** A place in the server folder. Refuses anything that would land outside it. */
    private static Path place(String name) {
        Path path = ROOT.resolve(name).normalize();
        if (!path.startsWith(ROOT) || path.equals(ROOT) || path.startsWith(OWN)) throw new Problem("The pack has a file in a place it may not use: " + name);
        return path;
    }

    // ---- the pack's files

    private void unpack(ZipFile zip) throws IOException {
        Set<String> mods = new LinkedHashSet<>();
        for (String[] line : all("mod")) mods.add(line[1]);
        List<ZipEntry> files = new ArrayList<>();
        for (ZipEntry entry : Collections.list(zip.entries())) {
            if (!entry.getName().startsWith("files/") || entry.isDirectory()) continue;
            files.add(entry);
            if (entry.getName().endsWith(".jar")) mods.add(entry.getName().substring(6));
        }
        // Mods an older version of the pack brought are removed. Mods people added themselves stay.
        for (String old : saved("mods").split("\n")) {
            if (!old.isEmpty() && !mods.contains(old) && Files.deleteIfExists(place(old))) say("Removed " + old);
        }
        save("mods", String.join("\n", mods));
        for (ZipEntry entry : files) {
            String name = entry.getName().substring(6);
            Path path = place(name);
            // Settings may have been changed on the server, so those are never overwritten.
            boolean accepted = name.equals("eula.txt") && value("eula").equals("true");
            if (Files.exists(path) && !name.endsWith(".jar") && !accepted) continue;
            Files.createDirectories(path.getParent());
            try (InputStream in = zip.getInputStream(entry)) {
                Files.copy(in, path, StandardCopyOption.REPLACE_EXISTING);
            }
        }
    }

    private void getMods() throws Exception {
        List<String[]> mods = all("mod");
        AtomicInteger done = new AtomicInteger();
        ExecutorService workers = Executors.newFixedThreadPool(6);
        List<Future<?>> jobs = new ArrayList<>();
        for (String[] mod : mods) {
            jobs.add(workers.submit(() -> {
                download(Arrays.asList(mod).subList(3, mod.length), mod[2], place(mod[1]));
                int count = done.incrementAndGet();
                if (count % 10 == 0 || count == mods.size()) say("Mods: " + count + " of " + mods.size());
                return null;
            }));
        }
        workers.shutdown();
        List<String> problems = new ArrayList<>();
        for (Future<?> job : jobs) {
            try {
                job.get();
            } catch (java.util.concurrent.ExecutionException error) {
                problems.add(error.getCause().getMessage());
            }
        }
        if (!problems.isEmpty()) throw new Problem(String.join("\n", problems));
    }

    // ---- the loader

    private void installLoader() throws Exception {
        String[] step = all("install").get(0); // install, version, Java, address, hash, arguments...
        if (saved("loader").equals(step[1])) return;
        say("Getting " + step[1]);
        if (step[2].isEmpty()) {
            download(Collections.singletonList(step[3]), step[4], place("minecraft_server.jar"));
        } else {
            Path installer = OWN.resolve("installer.jar");
            Files.createDirectories(ROOT.resolve("loader")); // Fabric and Quilt go in here, and want it to exist
            download(Collections.singletonList(step[3]), step[4], installer);
            List<String> command = new ArrayList<>(Arrays.asList(java(Integer.parseInt(step[2])), "-jar", installer.toString()));
            command.addAll(Arrays.asList(step).subList(5, step.length));
            if (run(command) != 0) throw new Problem("The installer for " + step[1] + " did not finish. Its messages are above.");
            Files.deleteIfExists(installer);
            Files.deleteIfExists(OWN.resolve("installer.jar.log"));
        }
        save("loader", step[1]);
    }

    /** What comes after "java" to start the loader. */
    private List<String> launch() throws IOException {
        String[] run = all("run").get(0);
        if (run[1].equals("jar")) return Arrays.asList("-jar", run[2]);
        // Newer Forge and NeoForge write a script that passes Java two files of arguments. The rest of
        // the script differs between versions, so only those two are used.
        Path script = ROOT.resolve(WINDOWS ? "run.bat" : "run.sh");
        if (Files.exists(script)) {
            Matcher found = Pattern.compile("@\\S+_args\\.txt").matcher(new String(Files.readAllBytes(script), StandardCharsets.UTF_8));
            List<String> files = new ArrayList<>();
            while (found.find()) files.add(found.group());
            if (!files.isEmpty()) return files;
        }
        // Older Forge leaves one jar to run, named after its version.
        try (Stream<Path> files = Files.list(ROOT)) {
            String name = files.map(p -> p.getFileName().toString())
                .filter(n -> n.endsWith(".jar") && n.toLowerCase().contains("forge") && n.contains(run[2]) && !n.contains("installer"))
                .findFirst().orElseThrow(() -> new Problem("Forge was installed, but there is nothing to start."));
            return Arrays.asList("-jar", name);
        }
    }

    private int start(String java, boolean sameJava, String[] args) throws Exception {
        List<String> command = new ArrayList<>();
        command.add(java);
        boolean memory = false;
        for (String flag : ManagementFactory.getRuntimeMXBean().getInputArguments()) {
            if (flag.startsWith("-agentlib") || (!sameJava && !flag.startsWith("-X") && !flag.startsWith("-D"))) continue;
            command.add(flag);
            memory |= flag.startsWith("-Xmx") || flag.contains("MaxRAM") || flag.contains("MaxHeapSize");
            if (flag.equals("-XX:+AlwaysPreTouch")) say("The flag -XX:+AlwaysPreTouch makes the server use its memory twice. Please remove it.");
        }
        if (!sameJava) command.add("-XX:+IgnoreUnrecognizedVMOptions");
        if (!memory) command.add("-Xmx" + goodMemory() + "M");
        command.addAll(launch());
        command.addAll(Arrays.asList(args));
        boolean noScreen = !WINDOWS && !System.getProperty("os.name").contains("Mac") && System.getenv("DISPLAY") == null && System.getenv("WAYLAND_DISPLAY") == null;
        if (args.length == 0 && (System.console() != null || noScreen)) command.add("nogui");
        return run(command);
    }

    /** Megabytes for the server when the start command does not say: about half, and some left for the system. */
    private static long goodMemory() {
        long total = 4096;
        java.lang.management.OperatingSystemMXBean system = ManagementFactory.getOperatingSystemMXBean();
        if (system instanceof com.sun.management.OperatingSystemMXBean) {
            total = ((com.sun.management.OperatingSystemMXBean) system).getTotalPhysicalMemorySize() >> 20;
        }
        long memory = Math.max(1024, Math.min(8192, Math.max(total / 2, Math.min(total - 1536, 4096))));
        say("Using " + memory + " MB of memory. To choose yourself, start it with: java -Xmx4G -jar server.jar");
        return memory;
    }

    /** Run a program with this one's input and output, and stop it when this one is stopped. */
    private static int run(List<String> command) throws Exception {
        ProcessBuilder builder = new ProcessBuilder(command).directory(ROOT.toFile()).inheritIO();
        if (!UTF8 && !WINDOWS) builder.environment().put("LC_ALL", "C.UTF-8");
        Process process = builder.start();
        Thread stop = new Thread(() -> {
            process.destroy(); // asks nicely, so Minecraft saves first
            try {
                process.waitFor();
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        });
        Runtime.getRuntime().addShutdownHook(stop);
        int code = process.waitFor();
        try {
            Runtime.getRuntime().removeShutdownHook(stop);
        } catch (IllegalStateException ignored) {
            // Already shutting down.
        }
        return code;
    }

    // ---- Java

    private static int runningJava() {
        String version = System.getProperty("java.specification.version");
        return Integer.parseInt(version.startsWith("1.") ? version.substring(2) : version);
    }

    private static String ownJava() {
        return Paths.get(System.getProperty("java.home"), "bin", WINDOWS ? "java.exe" : "java").toString();
    }

    private static String findJava(Path folder) throws IOException {
        if (!Files.isDirectory(folder)) return null;
        String name = WINDOWS ? "java.exe" : "java";
        try (Stream<Path> files = Files.walk(folder, 6)) {
            return files.filter(p -> p.getFileName().toString().equals(name) && p.getParent().getFileName().toString().equals("bin"))
                .map(Path::toString).findFirst().orElse(null);
        }
    }

    /** The Java that is already running when it fits, or a copy kept in this folder. */
    private static String java(int version) throws Exception {
        if (runningJava() == version) return ownJava();
        Path folder = OWN.resolve("java").resolve(Integer.toString(version));
        String found = findJava(folder);
        if (found != null) return found;

        String system = System.getProperty("os.name").toLowerCase();
        String os = WINDOWS ? "windows" : system.contains("mac") ? "mac" : Files.exists(Paths.get("/etc/alpine-release")) ? "alpine-linux" : "linux";
        String chip = System.getProperty("os.arch").toLowerCase();
        chip = chip.equals("aarch64") || chip.equals("arm64") ? "aarch64" : chip.startsWith("arm") ? "arm" : "x64";
        say("This server runs Java " + runningJava() + " but needs Java " + version + ". Getting a copy just for this folder.");
        // Some versions were only ever made for short-lived releases, so also try the next ones up.
        for (int candidate = version; candidate < version + 3; candidate++) {
            for (String type : os.equals("mac") && chip.equals("aarch64") ? new String[] {chip, "x64"} : new String[] {chip}) {
                String list;
                try (InputStream in = open("https://api.adoptium.net/v3/assets/latest/" + candidate + "/hotspot?image_type=jre&os=" + os + "&architecture=" + type)) {
                    list = new String(read(in), StandardCharsets.UTF_8);
                } catch (IOException error) {
                    continue;
                }
                Matcher found1 = Pattern.compile("\"package\"\\s*:\\s*\\{([^}]*)\\}").matcher(list);
                if (!found1.find()) continue;
                String link = field(found1.group(1), "link");
                Path archive = OWN.resolve(link.endsWith(".zip") ? "java.zip" : "java.tar.gz");
                download(Collections.singletonList(link), "sha256:" + field(found1.group(1), "checksum"), archive);
                Files.createDirectories(folder);
                if (link.endsWith(".zip")) unzip(archive, folder);
                else if (run(Arrays.asList("tar", "-xzf", archive.toString(), "-C", folder.toString())) != 0) throw new Problem("Java could not be unpacked.");
                Files.delete(archive);
                String java = findJava(folder);
                if (java != null) return java;
            }
        }
        say("No copy of Java " + version + " was found for this system. Trying the one that is here.");
        return ownJava();
    }

    private static String field(String json, String name) {
        Matcher found = Pattern.compile("\"" + name + "\"\\s*:\\s*\"([^\"]+)\"").matcher(json);
        if (!found.find()) throw new Problem("The Java download list was not what was expected.");
        return found.group(1);
    }

    private static void unzip(Path archive, Path folder) throws IOException {
        try (ZipInputStream zip = new ZipInputStream(Files.newInputStream(archive))) {
            for (ZipEntry entry = zip.getNextEntry(); entry != null; entry = zip.getNextEntry()) {
                Path path = folder.resolve(entry.getName()).normalize();
                if (!path.startsWith(folder)) throw new Problem("The Java download was not what was expected.");
                if (entry.isDirectory()) {
                    Files.createDirectories(path);
                } else {
                    Files.createDirectories(path.getParent());
                    Files.copy(zip, path, StandardCopyOption.REPLACE_EXISTING);
                }
            }
        }
    }

    // ---- downloads

    private static InputStream open(String address) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(address).openConnection();
        connection.setRequestProperty("User-Agent", "JackTheAsussieFarmerGamer/PackCreatorStudio");
        connection.setConnectTimeout(15_000);
        connection.setReadTimeout(60_000);
        if (connection.getResponseCode() != 200) throw new IOException("answered with error " + connection.getResponseCode());
        return connection.getInputStream();
    }

    /** Save a file, checked against a hash such as "sha512:ab12...". Does nothing when it is already there. */
    private static void download(List<String> addresses, String hash, Path path) throws Exception {
        if (Files.exists(path) && matches(path, hash)) return;
        Files.createDirectories(path.getParent());
        Path part = path.resolveSibling(path.getFileName() + ".part");
        String problem = "it has no download address";
        for (int attempt = 0; attempt < 3; attempt++) {
            if (attempt > 0) Thread.sleep(2000L * attempt);
            for (String address : addresses) {
                try (InputStream in = open(address)) {
                    Files.copy(in, part, StandardCopyOption.REPLACE_EXISTING);
                    if (matches(part, hash)) {
                        Files.move(part, path, StandardCopyOption.REPLACE_EXISTING);
                        return;
                    }
                    problem = "the file does not match its checksum";
                } catch (IOException error) {
                    problem = new URL(address).getHost() + ": " + error.getMessage();
                }
            }
        }
        Files.deleteIfExists(part);
        throw new Problem("Could not download " + path.getFileName() + " (" + problem + ")");
    }

    private static boolean matches(Path path, String hash) throws Exception {
        String[] parts = hash.split(":", 2);
        MessageDigest digest = MessageDigest.getInstance(parts[0].replace("sha", "SHA-"));
        try (InputStream in = Files.newInputStream(path)) {
            byte[] buffer = new byte[1 << 16];
            for (int n = in.read(buffer); n >= 0; n = in.read(buffer)) digest.update(buffer, 0, n);
        }
        StringBuilder text = new StringBuilder();
        for (byte b : digest.digest()) text.append(String.format("%02x", b));
        return text.toString().equalsIgnoreCase(parts[1]);
    }

    private static byte[] read(InputStream in) throws IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buffer = new byte[1 << 14];
        for (int n = in.read(buffer); n >= 0; n = in.read(buffer)) out.write(buffer, 0, n);
        in.close();
        return out.toByteArray();
    }
}
