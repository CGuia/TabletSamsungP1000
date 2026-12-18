package br.painel.pc;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.SecureRandom;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Acha o PC quando o roteador dá outro IP a ele. Pergunta aos 254 endereços da rede onde o PC estava,
 * porque um aviso geral (broadcast) não atravessa o roteador que fica entre o tablet e o PC.
 * A chave nunca é enviada na busca: o PC prova que a conhece respondendo a um número sorteado.
 */
final class Localizador {
    private static final int FALHAS_ANTES = 3;
    private static final long PAUSA_MIN_MS = 30000;
    private static final long PAUSA_MAX_MS = 300000;

    private int falhas;
    private long pausa = PAUSA_MIN_MS;
    private long proxima;

    void funcionou() {
        falhas = 0;
        pausa = PAUSA_MIN_MS;
        proxima = 0;
    }

    /** Novo endereço do PC, ou null se ainda não é hora de procurar ou se ele não foi achado. */
    String aposFalha(String endereco, String chave) {
        falhas++;
        long agora = System.nanoTime() / 1000000;
        if (falhas < FALHAS_ANTES || (proxima != 0 && agora < proxima)) {
            return null;
        }
        String novo = procurar(endereco, chave);
        proxima = System.nanoTime() / 1000000 + pausa;
        pausa = Math.min(pausa * 2, PAUSA_MAX_MS); // com o PC desligado, procura cada vez menos
        return novo;
    }

    static String procurar(String endereco, final String chave) {
        if (chave == null || chave.length() == 0 || !endereco.matches("\\d+\\.\\d+\\.\\d+\\.\\d+:\\d+")) {
            return null;
        }
        final String rede = endereco.substring(0, endereco.lastIndexOf('.') + 1);
        final String porta = endereco.substring(endereco.indexOf(':'));
        final AtomicReference<String> achado = new AtomicReference<String>();
        ExecutorService grupo = Executors.newFixedThreadPool(24);
        for (int i = 1; i < 255; i++) {
            final String ip = rede + i;
            grupo.execute(new Runnable() {
                public void run() {
                    if (achado.get() == null && ehOPc(ip, porta, chave)) {
                        achado.set(ip + porta);
                    }
                }
            });
        }
        grupo.shutdown();
        try {
            grupo.awaitTermination(60, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            grupo.shutdownNow();
            Thread.currentThread().interrupt();
        }
        return achado.get();
    }

    private static boolean ehOPc(String ip, String porta, String chave) {
        HttpURLConnection c = null;
        try {
            byte[] sorteio = new byte[16];
            new SecureRandom().nextBytes(sorteio);
            String numero = hex(sorteio);
            c = (HttpURLConnection) new URL("http://" + ip + porta + "/achar?n=" + numero).openConnection();
            c.setConnectTimeout(1500);
            c.setReadTimeout(4000);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("Connection", "close");
            if (c.getResponseCode() != 200 || c.getContentLength() != 64) {
                return false;
            }
            String resposta = new BufferedReader(new InputStreamReader(c.getInputStream(), "US-ASCII"), 128).readLine();
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(chave.getBytes("US-ASCII"), "HmacSHA256"));
            // o IP entra na conta para outro aparelho não poder repassar a resposta do PC como se fosse dele
            return hex(mac.doFinal((numero + " " + ip).getBytes("US-ASCII"))).equals(resposta);
        } catch (Exception e) {
            return false;
        } finally {
            if (c != null) {
                c.disconnect();
            }
        }
    }

    private static String hex(byte[] dados) {
        StringBuilder s = new StringBuilder();
        for (byte b : dados) {
            s.append(Character.forDigit(b >> 4 & 15, 16)).append(Character.forDigit(b & 15, 16));
        }
        return s.toString();
    }
}
