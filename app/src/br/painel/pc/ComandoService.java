package br.painel.pc;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.media.AudioManager;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.BatteryManager;
import android.os.IBinder;
import android.os.PowerManager;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.TimeZone;

/** Pergunta ao PC, pelo Wi-Fi, se há comandos. Só fala com o endereço salvo e só aceita a lista abaixo. */
public class ComandoService extends Service {
    private static final int AVISO = 1;
    private static final int PAUSA_APOS_ERRO_MS = 5000;

    private volatile boolean ligado;
    private Thread trabalho;
    private PowerManager.WakeLock acordado;
    private WifiManager.WifiLock wifi;

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }

    @Override
    public int onStartCommand(Intent i, int opcoes, int id) {
        if (trabalho == null) {
            Notification aviso = new Notification(R.drawable.icone, null, 0);
            PendingIntent abrir = PendingIntent.getActivity(this, 0, new Intent(this, PainelActivity.class), 0);
            Aviso.preencher(aviso, this, "Painel do PC", "Recebendo comandos do PC", abrir);
            startForeground(AVISO, aviso);
            ligado = true;
            acordado = ((PowerManager) getSystemService(Context.POWER_SERVICE))
                    .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "painel");
            acordado.setReferenceCounted(false);
            wifi = ((WifiManager) getSystemService(Context.WIFI_SERVICE)).createWifiLock("painel");
            wifi.setReferenceCounted(false);
            trabalho = new Thread(new Runnable() {
                public void run() {
                    buscarComandos();
                }
            });
            trabalho.start();
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        ligado = false;
        if (trabalho != null) {
            trabalho.interrupt();
            manterAcordado(false);
        }
        super.onDestroy();
    }

    private void buscarComandos() {
        String resultado = "";
        Localizador localizador = new Localizador();
        while (ligado) {
            try {
                HttpURLConnection c = conectar("/tablet/esperar");
                int[] b = bateria();
                c.setRequestProperty("X-Bateria", String.valueOf(b[0]));
                c.setRequestProperty("X-Energia", b[1] + " " + b[2]); // de onde vem e o que a bateria faz
                c.setRequestProperty("X-Tensao", b[3] + " " + b[4]); // milivolts e décimos de grau
                if (resultado.length() > 0) {
                    c.setRequestProperty("X-Resultado", URLEncoder.encode(resultado, "UTF-8"));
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
                        texto = "ERRO: " + e;
                    }
                    resultado = comando.getInt("id") + " " + texto;
                }
            } catch (Exception e) {
                SharedPreferences p = getSharedPreferences("painel", MODE_PRIVATE);
                String usado = p.getString("endereco", PainelActivity.ENDERECO_PADRAO);
                String novo = localizador.aposFalha(usado, p.getString("chave", ""));
                // não desfaz um endereço que a pessoa tenha digitado durante a busca
                if (novo != null && usado.equals(p.getString("endereco", PainelActivity.ENDERECO_PADRAO))) {
                    p.edit().putString("endereco", novo).commit();
                    continue;
                }
                try {
                    Thread.sleep(PAUSA_APOS_ERRO_MS);
                } catch (InterruptedException fim) {
                    return;
                }
            }
        }
    }

    private HttpURLConnection conectar(String caminho) throws IOException {
        SharedPreferences p = getSharedPreferences("painel", MODE_PRIVATE);
        URL url = new URL("http://" + p.getString("endereco", PainelActivity.ENDERECO_PADRAO) + caminho);
        HttpURLConnection c = (HttpURLConnection) url.openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(35000);
        c.setRequestProperty("X-Chave", p.getString("chave", ""));
        c.setRequestProperty("Connection", "close");
        return c;
    }

    private static void receber(HttpURLConnection c, OutputStream destino) throws IOException {
        try {
            if (c.getResponseCode() != 200) {
                throw new IOException("o PC respondeu " + c.getResponseCode());
            }
            InputStream entrada = c.getInputStream();
            byte[] parte = new byte[16384];
            int n;
            while ((n = entrada.read(parte)) > 0) {
                destino.write(parte, 0, n);
            }
        } finally {
            c.disconnect();
        }
    }

    private void manterAcordado(boolean sim) {
        if (sim) {
            acordado.acquire();
            wifi.acquire();
        } else {
            acordado.release();
            wifi.release();
        }
    }

    /** Nível, fonte (0 nenhuma, 1 tomada, 2 USB) e situação (2 carregando, 5 cheia) da bateria. Também aproveita para só impedir o descanso quando há energia externa. */
    private int[] bateria() {
        Intent b = registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        if (b == null) {
            manterAcordado(false);
            return new int[] {-1, 0, 0, 0, 0};
        }
        int fonte = b.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0);
        manterAcordado(fonte != 0);
        return new int[] {b.getIntExtra(BatteryManager.EXTRA_LEVEL, -1), fonte,
                b.getIntExtra(BatteryManager.EXTRA_STATUS, 0),
                b.getIntExtra(BatteryManager.EXTRA_VOLTAGE, 0), b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0)};
    }

    private String executar(String acao, String valor) throws Exception {
        if (acao.equals("painel")) {
            abrir(new Intent(this, PainelActivity.class));
        } else if (acao.equals("inicio")) {
            abrir(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME));
        } else if (acao.equals("tela") && valor.startsWith("android.settings.")) {
            abrir(new Intent(valor));
        } else if (acao.equals("volume")) {
            AudioManager som = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            som.adjustStreamVolume(AudioManager.STREAM_MUSIC,
                    valor.equals("mais") ? AudioManager.ADJUST_RAISE : AudioManager.ADJUST_LOWER,
                    AudioManager.FLAG_SHOW_UI);
        } else if (acao.equals("fuso") && TimeZone.getTimeZone(valor).getID().equals(valor)) {
            ((AlarmManager) getSystemService(Context.ALARM_SERVICE)).setTimeZone(valor);
        } else if (acao.equals("apps")) {
            return listarApps();
        } else if (acao.equals("abrir")) {
            Intent i = getPackageManager().getLaunchIntentForPackage(valor);
            if (i == null) {
                return "ERRO: aplicativo não encontrado: " + valor;
            }
            abrir(i);
        } else if (acao.equals("remover")) {
            abrir(new Intent(Intent.ACTION_DELETE, Uri.parse("package:" + valor)));
            return "Confirme a remoção na tela do tablet.";
        } else if (acao.equals("instalar")) {
            instalar(valor);
            return "Toque em Instalar na tela do tablet.";
        } else {
            return "ERRO: comando desconhecido: " + acao;
        }
        return "Pronto.";
    }

    private void abrir(Intent i) {
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        startActivity(i);
    }

    private String listarApps() {
        StringBuilder lista = new StringBuilder();
        for (ApplicationInfo a : getPackageManager().getInstalledApplications(0)) {
            if ((a.flags & ApplicationInfo.FLAG_SYSTEM) == 0) {
                lista.append(a.packageName).append('\n');
            }
        }
        return lista.toString().trim();
    }

    /** Baixa o APK do PC e abre o instalador do Android, que sempre pede a confirmação na tela. */
    @SuppressWarnings("deprecation")
    private void instalar(String nome) throws IOException {
        FileOutputStream saida = openFileOutput("instalar.apk", MODE_WORLD_READABLE);
        try {
            receber(conectar("/envio/" + nome), saida);
        } finally {
            saida.close();
        }
        Intent i = new Intent(Intent.ACTION_VIEW);
        i.setDataAndType(Uri.fromFile(new File(getFilesDir(), "instalar.apk")),
                "application/vnd.android.package-archive");
        abrir(i);
    }
}
