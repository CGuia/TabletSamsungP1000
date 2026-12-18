package br.painel.pc;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.text.InputType;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;

/** Mostra o painel do PC em tela cheia. Usa somente recursos que existem no Android 2.2 (API 8). */
public class PainelActivity extends Activity {
    static final String ENDERECO_PADRAO = "192.168.0.32:8765";
    private static final int TENTAR_DE_NOVO_MS = 5000;
    private static final int MENU_RECARREGAR = 1;
    private static final int MENU_ENDERECO = 2;

    private final Handler relogio = new Handler();
    private final Runnable abrir = new Runnable() {
        public void run() {
            // a chave vai depois do #, que o navegador não envia pela rede
            tela.loadUrl("http://" + endereco() + "/?t=" + System.currentTimeMillis()
                    + "#chave=" + ajustesSalvos().getString("chave", ""));
        }
    };
    // o ComandoService troca o endereço quando acha o PC em outro IP
    private final SharedPreferences.OnSharedPreferenceChangeListener mudanca =
            new SharedPreferences.OnSharedPreferenceChangeListener() {
                public void onSharedPreferenceChanged(SharedPreferences p, String nome) {
                    if ("endereco".equals(nome)) {
                        relogio.removeCallbacks(abrir);
                        relogio.post(abrir);
                    }
                }
            };
    private WebView tela;

    @Override
    protected void onCreate(Bundle estado) {
        super.onCreate(estado);
        guardarConfiguracao(getIntent());
        // acende a tela e mostra o painel por cima do bloqueio; com senha, ela continua protegendo o resto
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
                | WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
                | WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD);

        tela = new WebView(this);
        tela.setBackgroundColor(Color.rgb(14, 17, 22));
        tela.setScrollBarStyle(View.SCROLLBARS_INSIDE_OVERLAY);
        WebSettings ajustes = tela.getSettings();
        ajustes.setJavaScriptEnabled(true);
        ajustes.setCacheMode(WebSettings.LOAD_NO_CACHE);
        tela.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, int codigo, String descricao, String url) {
                mostrarErro();
            }
        });
        setContentView(tela);
        tela.requestFocus(View.FOCUS_DOWN);
        abrir.run();
        ajustesSalvos().registerOnSharedPreferenceChangeListener(mudanca);
        startService(new Intent(this, ComandoService.class));
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        if (guardarConfiguracao(i)) {
            recarregar();
        }
    }

    /** O programa de controle envia o endereço do PC e a chave pelo cabo USB. */
    private boolean guardarConfiguracao(Intent i) {
        String chave = i.getStringExtra("chave");
        String endereco = i.getStringExtra("endereco");
        if (chave == null || endereco == null) {
            return false;
        }
        ajustesSalvos().edit().putString("chave", chave).putString("endereco", endereco).commit();
        return true;
    }

    @Override
    protected void onResume() {
        super.onResume();
        tela.resumeTimers();
    }

    @Override
    protected void onPause() {
        tela.pauseTimers();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        ajustesSalvos().unregisterOnSharedPreferenceChangeListener(mudanca);
        relogio.removeCallbacks(abrir);
        tela.resumeTimers();
        tela.destroy();
        super.onDestroy();
    }

    private void mostrarErro() {
        String pagina = "<html><head><meta name='viewport' content='width=device-width'></head>"
                + "<body style='margin:0;background:#0e1116;color:#e8ebf0;font-family:sans-serif;text-align:center'>"
                + "<div style='width:430px;margin:105px auto 0;padding:26px 20px;background:#171b22;"
                + "border:1px solid #232933;-webkit-border-radius:12px'>"
                + "<div style='width:14px;height:14px;margin:0 auto 14px;background:#ff7b6b;-webkit-border-radius:7px'></div>"
                + "<div style='font-size:22px;font-weight:bold'>Sem conex&atilde;o com o PC</div>"
                + "<div style='margin-top:10px;font-size:14px;color:#9aa4b5'>Tentando de novo em " + endereco()
                + "<br>Se o endere&ccedil;o do PC mudou, o tablet procura o novo sozinho.</div></div></body></html>";
        tela.loadDataWithBaseURL(null, pagina, "text/html", "utf-8", null);
        relogio.removeCallbacks(abrir);
        relogio.postDelayed(abrir, TENTAR_DE_NOVO_MS);
    }

    private SharedPreferences ajustesSalvos() {
        return getSharedPreferences("painel", MODE_PRIVATE);
    }

    private String endereco() {
        return ajustesSalvos().getString("endereco", ENDERECO_PADRAO);
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        menu.add(0, MENU_RECARREGAR, 0, "Recarregar");
        menu.add(0, MENU_ENDERECO, 1, "Endereço do PC");
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        if (item.getItemId() == MENU_RECARREGAR) {
            recarregar();
            return true;
        }
        if (item.getItemId() == MENU_ENDERECO) {
            pedirEndereco();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    private void recarregar() {
        relogio.removeCallbacks(abrir);
        abrir.run();
    }

    private void pedirEndereco() {
        final EditText campo = new EditText(this);
        campo.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        campo.setSingleLine(true);
        campo.setText(endereco());
        new AlertDialog.Builder(this)
                .setTitle("Endereço do PC (IP:porta)")
                .setView(campo)
                .setPositiveButton("Salvar", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int qual) {
                        String novo = campo.getText().toString().trim();
                        if (novo.matches("[0-9.]+(:[0-9]{1,5})?")) {
                            ajustesSalvos().edit().putString("endereco", novo).commit();
                        }
                        recarregar();
                    }
                })
                .setNegativeButton("Cancelar", null)
                .show();
    }
}
