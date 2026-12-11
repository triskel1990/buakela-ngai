package io.github.triskel1990.buakela

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Boutons « Accepter / Refuser » de la notification d'un fichier proposé. */
class OfferReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        val id = intent.getStringExtra("id") ?: return
        ctx.getSystemService(NotificationManager::class.java).cancel(id.hashCode())
        val m = Hub.offers[id] ?: return  // déjà répondu, ou proposition annulée
        Hub.answerOffer(m, intent.action == ACCEPT)
    }

    companion object {
        const val ACCEPT = "io.github.triskel1990.buakela.ACCEPT"
        const val DECLINE = "io.github.triskel1990.buakela.DECLINE"
    }
}
