import java.io.IOException;

/** Run Kafka in the same JVM, with an explicit supervisor shutdown channel. */
public class ManagedKafka {
    public static void main(String[] args) throws Exception {
        Thread stopReader = new Thread(() -> {
            try {
                System.in.read();
            } catch (IOException ignored) {
                // A disconnected supervisor also requests shutdown.
            }
            System.exit(0);
        }, "campus-stop-reader");
        stopReader.setDaemon(true);
        stopReader.start();
        kafka.Kafka.main(args);
    }
}
