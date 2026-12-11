package io.github.triskel1990.buakela

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.Rect
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Base64
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class Msg(val mine: Boolean?, val text: String, val time: String)
class Transfer(val title: String, val incoming: Boolean) {
    var done = 0L; var total = 0L; var state = "wait"; var info = ""
}

/** État de l'app (thread principal uniquement) : connexion, personnes, discussions, transferts, notifications. */
object Hub {
    const val CH_MSG = "messages"
    const val CH_SERVICE = "service"
    private const val RETRY_MS = 3000L
    private const val AVATAR = 80
    private val main = Handler(Looper.getMainLooper())
    lateinit var app: Context
    private var started = false

    var client: Client? = null
    var status = "Connexion…"
    var myNick = ""
    val users = mutableListOf<String>()
    val chats = HashMap<String, MutableList<Msg>>()
    val unread = HashMap<String, Int>()
    val photos = HashMap<String, Bitmap>()
    val offers = LinkedHashMap<String, JSONObject>() // propositions de fichiers en attente de réponse
    val transfers = LinkedHashMap<String, Transfer>()
    private val saving = HashMap<String, Uri>()
    var updateUrl: String? = null
    var updateTag = ""

    var ui: (() -> Unit)? = null     // l'écran se redessine
    var askOffer: ((JSONObject) -> Unit)? = null // l'écran affiché pose la question
    var visibleChat: String? = null  // discussion à l'écran (pas de notification pour elle)

    private val prefs get() = app.getSharedPreferences("cfg", Context.MODE_PRIVATE)
    val nick: String get() = prefs.getString("nick", "") ?: ""
    val myAvatar: String? get() = prefs.getString("avatar", null)

    fun start(ctx: Context) {
        if (started) return
        started = true
        app = ctx.applicationContext
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_MSG, "Messages", NotificationManager.IMPORTANCE_HIGH))
        nm.createNotificationChannel(NotificationChannel(CH_SERVICE, "Connexion", NotificationManager.IMPORTANCE_MIN))
        myAvatar?.let { decodeAvatar(it) }?.let { photos[nick] = it }
        Thread({ connectLoop() }, "buakela-connexion").apply { isDaemon = true }.start()
        Thread({ checkUpdate() }, "buakela-maj").apply { isDaemon = true }.start()
    }

    private fun connectLoop() {
        while (true) {
            if (client == null && nick.isNotBlank()) {
                try {
                    val (h, p) = lookupAddress()
                    val c = Client(h, p, nick) { m -> main.post { handle(m) } }
                    main.post { client = c; status = "Connecté"; refresh() }
                } catch (e: Exception) {
                    main.post { status = "Serveur injoignable — nouvel essai…"; refresh() }
                }
            }
            Thread.sleep(RETRY_MS)
        }
    }

    fun reconnect() {
        client?.close() // le lecteur envoie "disconnected", la boucle se reconnecte avec le nouveau pseudo
    }

    fun refresh() { ui?.invoke() }

    private fun now() = SimpleDateFormat("HH:mm", Locale.FRANCE).format(Date())

    private fun handle(m: JSONObject) {
        when (m.optString("t")) {
            "welcome" -> {
                myNick = m.optString("nick")
                myAvatar?.let { a -> client?.let { c -> Thread { runCatching { c.setAvatar(a) } }.start() } }
                photos[nick]?.let { photos[myNick] = it }
            }
            "users" -> {
                val list = m.optJSONArray("list")
                users.clear()
                for (i in 0 until (list?.length() ?: 0)) list!!.optString(i).takeIf { it != myNick }?.let { users.add(it) }
            }
            "profile" -> decodeAvatar(m.optString("avatar"))?.let { photos[m.optString("nick")] = it }
            "chat" -> {
                val who = m.optString("from")
                val text = m.optString("text")
                addMsg(who, false, text)
                if (visibleChat != who) {
                    unread[who] = (unread[who] ?: 0) + 1
                    notify(who.hashCode(), who, text, who)
                }
            }
            "chat_gone" -> addMsg(m.optString("who"), null, "${m.optString("who")} n'est plus connecté : message non remis")
            "offer" -> {
                offers[m.optString("id")] = m
                val who = m.optString("from")
                val what = "${safeName(m)} (${human(m.optLong("size"))})"
                addMsg(who, null, "📎 $who propose $what")
                val ask = askOffer
                if (ask != null) ask(m) else notify(m.optString("id").hashCode(), who, "veut vous envoyer $what", who)
            }
            "decline" -> transfers[m.optString("id")]?.let { it.state = "fail"; it.info = "refusé par ${m.optString("from")}" }
            "gone" -> transfers[m.optString("id")]?.let { it.state = "fail"; it.info = "${m.optString("who")} n'est pas connecté" }
            "progress" -> progress(m)
            "disconnected" -> {
                client = null
                users.clear()
                status = "Déconnecté — reconnexion…"
            }
        }
        refresh()
    }

    private fun progress(m: JSONObject) {
        val id = m.optString("id")
        val t = transfers[id] ?: return
        t.done = m.optLong("done"); t.total = m.optLong("total"); t.state = m.optString("state"); t.info = m.optString("info")
        val uri = saving[id] ?: return
        if (t.state == "done") {
            app.contentResolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            saving.remove(id)
            t.info = "dans Téléchargements/BUAKELA NGAI"
        } else if (t.state == "fail") {
            runCatching { app.contentResolver.delete(uri, null, null) } // fichier incomplet : on ne le garde pas
            saving.remove(id)
        }
    }

    fun addMsg(who: String, mine: Boolean?, text: String) {
        chats.getOrPut(who) { mutableListOf() }.add(Msg(mine, text, now()))
    }

    fun sendChat(to: String, text: String): Boolean {
        val c = client ?: return false
        Thread { runCatching { c.chat(to, text) } }.start()
        addMsg(to, true, text)
        refresh()
        return true
    }

    fun sendFile(to: String, uri: Uri) {
        val c = client ?: return
        var name = "fichier"
        var size = -1L
        app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
            if (it.moveToFirst()) {
                name = it.getString(0) ?: name
                if (!it.isNull(1)) size = it.getLong(1)
            }
        }
        if (size < 0) return
        val o = Outgoing(to, name, size) { app.contentResolver.openInputStream(uri) ?: throw IOException("fichier illisible") }
        Thread {
            val id = runCatching { c.offer(o) }.getOrNull() ?: return@Thread
            main.post {
                transfers[id] = Transfer("→ $to : $name (${human(size)})", false).also { it.total = size; it.info = "en attente d'acceptation…" }
                addMsg(to, null, "📎 $name proposé")
                refresh()
            }
        }.start()
    }

    fun answerOffer(m: JSONObject, yes: Boolean) {
        val id = m.optString("id")
        offers.remove(id)
        val c = client ?: return
        val from = m.optString("from")
        if (!yes) {
            Thread { runCatching { c.decline(id, from) } }.start()
            refresh()
            return
        }
        val name = safeName(m)
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name)
            put(MediaStore.Downloads.RELATIVE_PATH, "Download/BUAKELA NGAI")
            put(MediaStore.Downloads.IS_PENDING, 1)
        }
        val uri = app.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return
        saving[id] = uri
        transfers[id] = Transfer("← $from : $name (${human(m.optLong("size"))})", true).also { it.total = m.optLong("size") }
        c.accept(m) { app.contentResolver.openOutputStream(uri) ?: throw IOException("enregistrement impossible") }
        refresh()
    }

    /** Nom venant du réseau : jamais de chemin. */
    fun safeName(m: JSONObject) = m.optString("name", "fichier").substringAfterLast('/').substringAfterLast('\\').ifBlank { "fichier" }

    fun setMyPhoto(uri: Uri?) {
        val b64 = uri?.let { makeAvatar(it) }
        prefs.edit().putString("avatar", b64).apply()
        if (b64 != null) {
            decodeAvatar(b64)?.let { photos[nick] = it; if (myNick.isNotEmpty()) photos[myNick] = it }
            client?.let { c -> Thread { runCatching { c.setAvatar(b64) } }.start() }
        } else {
            photos.remove(nick); photos.remove(myNick)
        }
        refresh()
    }

    fun saveNick(n: String) {
        val changed = n != nick
        prefs.edit().putString("nick", n).apply()
        if (changed) reconnect()
    }

    /** Photo choisie -> PNG rond 80 px en base64 (même format que la version PC). */
    private fun makeAvatar(uri: Uri): String? {
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        app.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, opts) }
        var sample = 1
        while (minOf(opts.outWidth, opts.outHeight) / (sample * 2) >= AVATAR * 2) sample *= 2
        val src = app.contentResolver.openInputStream(uri)?.use {
            BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = sample })
        } ?: return null
        val side = minOf(src.width, src.height)
        val out = Bitmap.createBitmap(AVATAR, AVATAR, Bitmap.Config.ARGB_8888)
        val cv = Canvas(out)
        val p = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
        cv.drawCircle(AVATAR / 2f, AVATAR / 2f, AVATAR / 2f, p)
        p.xfermode = PorterDuffXfermode(PorterDuff.Mode.SRC_IN)
        val l = (src.width - side) / 2
        val t = (src.height - side) / 2
        cv.drawBitmap(src, Rect(l, t, l + side, t + side), Rect(0, 0, AVATAR, AVATAR), p)
        val bytes = ByteArrayOutputStream().also { out.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
        return Base64.encodeToString(bytes, Base64.NO_WRAP)
    }

    /** Photo venue du réseau : ignorée si illisible ou trop grande. */
    private fun decodeAvatar(b64: String): Bitmap? {
        if (b64.isEmpty() || b64.length > 60_000) return null
        return runCatching {
            val bytes = Base64.decode(b64, Base64.DEFAULT)
            val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
            if (opts.outWidth in 1..400 && opts.outHeight in 1..400) BitmapFactory.decodeByteArray(bytes, 0, bytes.size) else null
        }.getOrNull()
    }

    fun notify(id: Int, title: String, text: String, openChat: String?) {
        val i = Intent(app, MainActivity::class.java).putExtra("chat", openChat).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val pi = PendingIntent.getActivity(app, id, i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val b = Notification.Builder(app, CH_MSG)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setContentIntent(pi)
        photos[title]?.let { b.setLargeIcon(it) }
        runCatching { app.getSystemService(NotificationManager::class.java).notify(id, b.build()) } // refusé si notifications coupées
    }

    private fun checkUpdate() {
        runCatching {
            val c = URL("https://api.github.com/repos/triskel1990/buakela-ngai/releases/latest").openConnection() as HttpURLConnection
            c.setRequestProperty("Accept", "application/vnd.github+json")
            c.connectTimeout = 10_000; c.readTimeout = 10_000
            val rel = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
            val tag = rel.optString("tag_name")
            val current = app.packageManager.getPackageInfo(app.packageName, 0).versionName ?: "0"
            if (!isNewer(tag, current)) return@runCatching
            val assets = rel.optJSONArray("assets") ?: return@runCatching
            for (i in 0 until assets.length()) {
                val a = assets.getJSONObject(i)
                val url = a.optString("browser_download_url")
                if (a.optString("name") == "BUAKELA-NGAI.apk" && url.startsWith("https://github.com/")) {
                    main.post { updateUrl = url; updateTag = tag; refresh() }
                }
            }
        }
    }
}

fun human(n: Long): String {
    var v = n.toDouble()
    for (u in listOf("o", "Ko", "Mo", "Go")) {
        if (v < 1024 || u == "Go") return if (u == "o") "${v.toLong()} $u" else String.format(Locale.FRANCE, "%.1f %s", v, u)
        v /= 1024
    }
    return "$n o"
}
