package io.github.triskel1990.buakela

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder

/** Garde la connexion ouverte quand l'app est en arrière-plan, pour recevoir messages et fichiers. */
class BuakelaService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val pi = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(this, Hub.CH_SERVICE)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle("BUAKELA NGAI")
            .setContentText("Connecté : prêt à recevoir messages et fichiers")
            .setContentIntent(pi)
            .setOngoing(true)
            .build()
        Hub.start(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else startForeground(1, n)
        return START_STICKY
    }
}
