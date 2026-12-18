package br.painel.pc;

import android.app.Notification;
import android.app.PendingIntent;
import android.content.Context;

/**
 * Preenche a notificação do jeito do Android 2.x. O método setLatestEventInfo existe no tablet, mas
 * foi retirado do SDK atual, por isso é chamado por reflexão.
 */
final class Aviso {
    private Aviso() {
    }

    static void preencher(Notification n, Context c, String titulo, String texto, PendingIntent abrir) {
        try {
            Notification.class
                    .getMethod("setLatestEventInfo", Context.class, CharSequence.class,
                            CharSequence.class, PendingIntent.class)
                    .invoke(n, c, titulo, texto, abrir);
        } catch (Exception e) {
            n.contentIntent = abrir;
        }
    }
}
