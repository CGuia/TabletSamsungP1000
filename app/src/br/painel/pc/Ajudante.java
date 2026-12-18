package br.painel.pc;

import android.os.IBinder;
import android.os.SystemClock;
import android.view.MotionEvent;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.GZIPOutputStream;

/**
 * Programa que o PC liga pelo cabo (app_process, usuário "shell") e que continua rodando depois que o
 * cabo sai. Tem as permissões do adb, por isso faz pelo Wi-Fi o que um app comum não pode. Para quando
 * o tablet é reiniciado ou quando o PC liga um ajudante mais novo.
 */
public final class Ajudante {
    private static final String APK = "/data/local/tmp/ajudante.apk";
    private static final String TELA = "/sys/class/graphics/fb0/";

    private static String pc;
    private static String chave;
    private static final String INSTANCIA = String.valueOf(System.currentTimeMillis());

    private Ajudante() {
    }

    public static void main(String[] args) {
        pc = args[0];
        chave = System.getenv("CHAVE");
        System.out.println("ajudante ligado");
        String resultado = "";
        Localizador localizador = new Localizador();
        while (true) {
            try {
                HttpURLConnection c = conectar("/ajudante/esperar");
                if (resultado.length() > 0) {
                    c.setRequestProperty("X-Resultado", URLEncoder.encode(resultado, "UTF-8"));
                }
                if (c.getResponseCode() == 410) {
                    System.out.println("substituido por outro ajudante");
                    System.exit(0);
                }
                ByteArrayOutputStream corpo = new ByteArrayOutputStream();
                receber(c, corpo);
                localizador.funcionou();
                resultado = "";
                JSONObject comando = new JSONObject(new String(corpo.toByteArray(), "UTF-8"));
                if (comando.has("id")) {
                    String texto;
                    try {
                        texto = executar(comando.getString("acao"), comando.optString("valor"));
                    } catch (Exception e) {
                        texto = "ERRO: " + (e.getCause() == null ? e : e.getCause());
                    }
                    resultado = comando.getInt("id") + " " + texto;
                }
            } catch (Exception e) {
                String novo = localizador.aposFalha(pc, chave);
                if (novo != null) {
                    System.out.println("PC achado em " + novo);
                    pc = novo;
                    continue;
                }
                try {
                    Thread.sleep(5000);
                } catch (InterruptedException ignorado) {
                    // tenta de novo
                }
            }
        }
    }

    private static HttpURLConnection conectar(String caminho) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL("http://" + pc + caminho).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(35000);
        c.setRequestProperty("X-Chave", chave);
        c.setRequestProperty("X-Painel", "1");
        c.setRequestProperty("X-Instancia", INSTANCIA);
        c.setRequestProperty("Connection", "close");
        return c;
    }

    private static void receber(HttpURLConnection c, OutputStream destino) throws IOException {
        try {
            if (c.getResponseCode() != 200) {
                throw new IOException("o PC respondeu " + c.getResponseCode());
            }
            copiar(c.getInputStream(), destino);
        } finally {
            c.disconnect();
        }
    }

    private static void copiar(InputStream de, OutputStream para) throws IOException {
        byte[] parte = new byte[16384];
        int n;
        while ((n = de.read(parte)) > 0) {
            para.write(parte, 0, n);
        }
    }

    private static String executar(String acao, String valor) throws Exception {
        if (acao.equals("tecla") && valor.matches("[0-9]{1,3}")) {
            return tecla(valor);
        }
        if (acao.equals("desbloquear")) {
            return desbloquear();
        }
        if (acao.equals("painel")) {
            return rodar("am", "start", "-n", "br.painel.pc/.PainelActivity");
        }
        if (acao.equals("remover") && valor.matches("[\\w.]+")) {
            return rodar("pm", "uninstall", valor);
        }
        if (acao.equals("instalar") && valor.matches("[0-9a-f]{16}\\.apk")) {
            FileOutputStream saida = new FileOutputStream(APK);
            try {
                receber(conectar("/envio/" + valor), saida);
            } finally {
                saida.close();
            }
            try {
                rodar("chmod", "644", APK);
                return rodar("pm", "install", "-r", APK);
            } finally {
                new File(APK).delete();
            }
        }
        if (acao.equals("renovar")) {
            return renovar();
        }
        if (acao.equals("diagnostico")) {
            return diagnosticar(valor);
        }
        if (acao.equals("capturar")) {
            return capturar();
        }
        return "ERRO: comando desconhecido: " + acao;
    }

    /** Liga o ajudante que veio no app recém-instalado. Este aqui sai quando o PC avisa que foi substituído. */
    private static String renovar() throws Exception {
        String apk = rodar("pm", "path", "br.painel.pc").replace("package:", "").trim();
        if (!apk.matches("/[\\w./-]+\\.apk")) {
            return "ERRO: " + apk;
        }
        ProcessBuilder b = new ProcessBuilder("sh", "-c", "app_process /system/bin br.painel.pc.Ajudante " + pc
                + " </dev/null >/data/local/tmp/ajudante.log 2>&1 &");
        b.environment().put("CLASSPATH", apk);
        b.start().waitFor();
        return "Pronto.";
    }

    /** Voltar, Início e Menu não têm efeito na tela de bloqueio, então ela sai da frente primeiro. */
    private static String tecla(String codigo) throws Exception {
        if (codigo.equals("26") && !telaAcesa()) {
            acender(); // uma tecla enviada por programa apaga a tela, mas não acende
            return "Pronto.";
        }
        boolean navegar = codigo.equals("3") || codigo.equals("4") || codigo.equals("82");
        if (navegar) {
            desbloquear();
        }
        String saida = rodar("input", "keyevent", codigo);
        if (codigo.equals("3")) {
            Thread.sleep(1200); // sair do painel pode mostrar o bloqueio que estava atrás dele
            desbloquear();
        }
        return saida;
    }

    private static Object servico(String nome, String interfaceDele) throws Exception {
        Object binder = Class.forName("android.os.ServiceManager").getMethod("getService", String.class)
                .invoke(null, nome);
        return Class.forName(interfaceDele + "$Stub").getMethod("asInterface", IBinder.class).invoke(null, binder);
    }

    private static boolean telaAcesa() throws Exception {
        Object energia = servico("power", "android.os.IPowerManager");
        return (Boolean) energia.getClass().getMethod("isScreenOn").invoke(energia);
    }

    private static void acender() throws Exception {
        Object energia = servico("power", "android.os.IPowerManager");
        energia.getClass().getMethod("userActivityWithForce", long.class, boolean.class, boolean.class)
                .invoke(energia, SystemClock.uptimeMillis(), false, true);
        Thread.sleep(1000);
    }

    /** Arrasta o cadeado, como o dedo faria. Com senha ou padrão no tablet, o bloqueio continua valendo. */
    private static String desbloquear() throws Exception {
        if (!telaAcesa()) {
            acender();
        }
        String janelas = rodar("dumpsys", "window");
        if (!Pattern.compile("mCurrentFocus=.*Keyguard").matcher(janelas).find()) {
            return "Pronto.";
        }
        Matcher m = Pattern.compile("mRotation=(\\d)").matcher(janelas);
        boolean emPe = m.find() && Integer.parseInt(m.group(1)) % 2 == 0;
        if (emPe) {
            arrastar(80, 835, 520, 835);
        } else {
            arrastar(80, 480, 900, 480);
        }
        Thread.sleep(1000);
        return "Pronto.";
    }

    private static void arrastar(float x1, float y1, float x2, float y2) throws Exception {
        Object janelas = servico("window", "android.view.IWindowManager");
        Method enviar = janelas.getClass().getMethod("injectPointerEvent", MotionEvent.class, boolean.class);
        long inicio = SystemClock.uptimeMillis();
        int passos = 20;
        for (int i = 0; i <= passos + 1; i++) {
            float f = Math.min(i, passos) / (float) passos;
            int tipo = i == 0 ? MotionEvent.ACTION_DOWN : i > passos ? MotionEvent.ACTION_UP : MotionEvent.ACTION_MOVE;
            MotionEvent e = MotionEvent.obtain(inicio, SystemClock.uptimeMillis(), tipo,
                    x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, 0);
            enviar.invoke(janelas, e, true);
            e.recycle();
            Thread.sleep(20);
        }
    }

    private static String rodar(String... comando) throws Exception {
        Process p = new ProcessBuilder(comando).redirectErrorStream(true).start();
        p.getOutputStream().close();
        ByteArrayOutputStream saida = new ByteArrayOutputStream();
        copiar(p.getInputStream(), saida);
        p.waitFor();
        String texto = new String(saida.toByteArray(), "UTF-8").trim();
        return texto.length() == 0 ? "Pronto." : texto;
    }

    private static int[] ler(String arquivo) throws IOException {
        BufferedReader r = new BufferedReader(new FileReader(TELA + arquivo), 256);
        try {
            String[] partes = r.readLine().trim().split(",");
            int[] numeros = new int[partes.length];
            for (int i = 0; i < partes.length; i++) {
                numeros[i] = Integer.parseInt(partes[i].trim());
            }
            return numeros;
        } finally {
            r.close();
        }
    }

    /** Envia ao PC os pontos da tela (compactados); o PC monta a imagem. */
    private static String capturar() throws Exception {
        Matcher m = Pattern.compile("mRotation=(\\d)").matcher(rodar("dumpsys", "window"));
        String rotacao = m.find() ? m.group(1) : "1";
        int altura = ler("virtual_size")[1] / 2; // a memória da tela guarda dois quadros
        int passo = ler("stride")[0];
        byte[] pontos = new byte[passo * altura];
        DataInputStream fb = new DataInputStream(new BufferedInputStream(new FileInputStream("/dev/graphics/fb0"), 65536));
        try {
            fb.readFully(new byte[ler("pan")[1] * passo]);
            fb.readFully(pontos);
        } finally {
            fb.close();
        }
        entregar(pontos);
        int bits = ler("bits_per_pixel")[0];
        return passo * 8 / bits + " " + altura + " " + bits + " " + rotacao;
    }

    /** Informações do tablet, só de leitura, para descobrir a causa de um problema. */
    private static String diagnosticar(String assunto) throws Exception {
        String[] comando;
        if (assunto.equals("log")) {
            comando = new String[] {"logcat", "-d", "-v", "time"};
        } else if (assunto.equals("pacotes")) {
            comando = new String[] {"pm", "list", "packages", "-f"};
        } else if (assunto.equals("propriedades")) {
            comando = new String[] {"getprop"};
        } else if (assunto.equals("processos")) {
            comando = new String[] {"ps"};
        } else if (assunto.equals("dispositivos")) {
            comando = new String[] {"ls", "-l", "/dev"};
        } else if (assunto.equals("energia")) {
            entregar(lerEnergia().getBytes("UTF-8"));
            return "Pronto.";
        } else if (assunto.matches("(activity|window|power|media\\.audio_flinger|battery|package)")) {
            comando = new String[] {"dumpsys", assunto};
        } else {
            return "ERRO: assunto desconhecido: " + assunto;
        }
        entregar(rodar(comando).getBytes("UTF-8"));
        return "Pronto.";
    }

    /** Valores do circuito de carga, como o sistema os publica. */
    private static String lerEnergia() {
        StringBuilder texto = new StringBuilder();
        File[] fontes = new File("/sys/class/power_supply").listFiles();
        for (int i = 0; fontes != null && i < fontes.length; i++) {
            File[] valores = fontes[i].listFiles();
            for (int k = 0; valores != null && k < valores.length; k++) {
                if (!valores[k].isFile() || valores[k].getName().equals("uevent")) {
                    continue;
                }
                texto.append(fontes[i].getName()).append('/').append(valores[k].getName()).append('=');
                try {
                    BufferedReader r = new BufferedReader(new FileReader(valores[k]), 256);
                    try {
                        texto.append(r.readLine());
                    } finally {
                        r.close();
                    }
                } catch (IOException e) {
                    texto.append("(sem leitura)");
                }
                texto.append('\n');
            }
        }
        return texto.toString();
    }

    private static void entregar(byte[] dados) throws Exception {
        ByteArrayOutputStream corpo = new ByteArrayOutputStream();
        GZIPOutputStream gz = new GZIPOutputStream(corpo);
        gz.write(dados);
        gz.finish();
        HttpURLConnection c = conectar("/ajudante/captura");
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/octet-stream");
        c.setFixedLengthStreamingMode(corpo.size());
        corpo.writeTo(c.getOutputStream());
        receber(c, new ByteArrayOutputStream());
    }
}
