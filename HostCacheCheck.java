import java.net.InetAddress;
import java.security.Security;
import java.time.LocalTime;

public class HostCacheCheck {
    public static void main(String[] args) throws Exception {
        System.out.println("=== JVM Cache & RMI Settings ===");
        System.out.println("Security networkaddress.cache.ttl          : " + Security.getProperty("networkaddress.cache.ttl"));
        System.out.println("Security networkaddress.cache.negative.ttl : " + Security.getProperty("networkaddress.cache.negative.ttl"));
        System.out.println("System sun.net.inetaddr.ttl                : " + System.getProperty("sun.net.inetaddr.ttl"));
        System.out.println("System java.rmi.server.hostname            : " + System.getProperty("java.rmi.server.hostname"));
        System.out.println("================================\n");

        while (true) {
            try {
                InetAddress local = InetAddress.getLocalHost();
                System.out.printf("[%s] getLocalHost() -> %s%n", LocalTime.now().withNano(0), local);
            } catch (Exception e) {
                System.out.printf("[%s] Lookup failed -> %s%n", LocalTime.now().withNano(0), e.getMessage());
            }
            Thread.sleep(2000);
        }
    }
}
