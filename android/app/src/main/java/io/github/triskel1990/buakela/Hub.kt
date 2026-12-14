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
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.PowerManager
import android.os.Looper
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class Msg(val mine: Boolean?, val text: String, val time: String, val mid: String? = null) {
    var seen = false  // mon message a été vu par l'autre
}
class Transfer(val title: String, val incoming: Boolean) {
    var done = 0L; var total = 0L; var state = "wait"; var info = ""
    var t0 = 0L; var d0 = 0L; var speed = 0.0  // vitesse mesurée toutes les 2 s (octets/s)
}

/** État de l'app (thread principal uniquement) : connexion, personnes, discussions, transferts, notifications. */
object Hub {
    const val CH_MSG = "messages"
    const val CH_SERVICE = "service"
    private const val RETRY_MS = 3000L
    private const val UPDATE_EVERY_MS = 3 * 3600_000L
    private const val UPDATE_NOTIF = 777
    private const val HOST_CHECK_MS = 30_000L     // serveur : vérifie qu'il est seul ; client : suit l'annuaire
    private const val REPUBLISH_MS = 300_000L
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
    // identifiant secret de ce téléphone : après une coupure réseau, le serveur le reconnaît (pas de « (2) »)
    private val dev: String get() = prefs.getString("dev", null) ?: newId().also { prefs.edit().putString("dev", it).apply() }
    @Volatile private var lastUpdateCheck = 0L

    fun start(ctx: Context) {
        if (started) return
        started = true
        app = ctx.applicationContext
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_MSG, "Messages", NotificationManager.IMPORTANCE_HIGH))
        nm.createNotificationChannel(NotificationChannel(CH_SERVICE, "Connexion", NotificationManager.IMPORTANCE_MIN))
        myAvatar?.let { decodeAvatar(it) }?.let { photos[nick] = it }
        loadChats()
        watchNetwork()
        loadJobs()
        updateLocks()
        Thread({ connectLoop() }, "buakela-connexion").apply { isDaemon = true }.start()
        Thread({ watchDirectory() }, "buakela-annuaire").apply { isDaemon = true }.start()
        Thread({ while (true) { checkUpdate(); Thread.sleep(UPDATE_EVERY_MS) } }, "buakela-maj").apply { isDaemon = true }.start()
    }

    private fun connectLoop() {
        while (true) {
            if (client == null && nick.isNotBlank()) {
                try {
                    // le serveur publié répond ? on le rejoint. Sinon ce téléphone devient le serveur du groupe.
                    val published = runCatching { lookupAddress() }.getOrNull()
                    val pubId = published?.let { serverId(it.first, it.second) }
                    val local = relay
                    val (h, p) = when {
                        pubId != null && pubId == local?.instance -> "127.0.0.1" to local.port
                        pubId != null -> published
                        else -> "127.0.0.1" to becomeServer().port
                    }
                    val c = Client(h, p, nick, dev) { m -> main.post { handle(m) } }
                    main.post { client = c; status = if (h == "127.0.0.1") "Connecté (ce téléphone est le serveur)" else "Connecté"; refresh() }
                } catch (e: Exception) {
                    main.post { status = "Serveur injoignable — nouvel essai…"; refresh() }
                }
            }
            Thread.sleep(RETRY_MS)
        }
    }

    // ---- chaque appareil peut être le serveur : un seul publié à la fois, les autres en réserve
    @Volatile private var relay: Relay? = null
    @Volatile private var tunnel: Tunnel? = null
    @Volatile private var hosting = false

    @Synchronized private fun becomeServer(): Relay {
        relay?.let { return it }
        val r = Relay().start()
        relay = r
        hosting = true
        Thread({ hostLoop(r) }, "buakela-serveur").apply { isDaemon = true }.start()
        return r
    }

    /** Tunnel + publication tant que personne d'autre ne sert ; s'il y a déjà un serveur actif, on lui laisse la place. */
    private fun hostLoop(r: Relay) {
        var addr: String? = null
        var lastPublish = 0L
        while (hosting && relay === r) {
            try {
                if (tunnel?.alive != true) {
                    tunnel?.close()
                    val t = Tunnel(r.port, java.io.File(app.filesDir, "cle_tunnel"))
                    addr = t.open(); tunnel = t; lastPublish = 0L
                }
                val other = runCatching { lookupAddress() }.getOrNull()
                val otherId = other?.let { serverId(it.first, it.second) }
                if (otherId != null && otherId != r.instance) { stepDown(r); return }  // un autre serveur actif : réserve
                val a = addr
                if (a != null && (otherId == null || System.currentTimeMillis() - lastPublish > REPUBLISH_MS)) {
                    publishAddress(a); lastPublish = System.currentTimeMillis()
                }
            } catch (_: Exception) {
            }
            Thread.sleep(HOST_CHECK_MS)
        }
    }

    @Synchronized private fun stepDown(r: Relay) {
        if (relay !== r) return
        hosting = false
        tunnel?.close(); tunnel = null
        relay = null
        r.close()  // notre propre connexion tombe : elle se refait vers le serveur actif
    }

    /** Appareil en simple client : si le serveur publié change (autre appareil, tunnel renouvelé), on le suit. */
    private fun watchDirectory() {
        while (true) {
            Thread.sleep(HOST_CHECK_MS)
            val c = client ?: continue
            if (c.host == "127.0.0.1") continue
            val pub = runCatching { lookupAddress() }.getOrNull() ?: continue
            if (pub != c.host to c.port && serverId(pub.first, pub.second) != null) runCatching { c.close() }
        }
    }

    private val unseen = mutableMapOf<String, MutableList<String>>()  // pseudo -> ses messages pas encore vus

    /** Discussion affichée à l'écran : on envoie « Vu » à l'autre. */
    fun markSeen(who: String) {
        val ids = unseen.remove(who) ?: return
        val c = client ?: return
        Thread { runCatching { c.seen(who, ids) } }.start()
    }

    /** Bouton Vider : retire les transferts terminés ou échoués. */
    fun clearTransfers() {
        transfers.entries.removeIf { it.value.state == "done" || it.value.state == "fail" }
        refresh()
    }

    fun reconnect() {
        client?.close() // le lecteur envoie "disconnected", la boucle se reconnecte avec le nouveau pseudo
    }

    fun refresh() { ui?.invoke() }

    private fun now() = SimpleDateFormat("dd/MM HH:mm", Locale.FRANCE).format(Date())

    /** Wi-Fi <-> 4G, ou réseau retrouvé après la veille : reconnexion tout de suite (sinon on attendait 80 s
     *  qu'un battement manque, et on restait « hors ligne » entre-temps). */
    private fun watchNetwork() {
        runCatching {
            app.getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                private var last: Network? = null
                override fun onAvailable(network: Network) {
                    val prev = last
                    last = network
                    if (prev != null && prev != network) main.post { reconnect() }
                }
                override fun onLost(network: Network) {
                    if (network == last) main.post { reconnect() }
                }
            })
        }
    }

    // ---- discussions gardées sur le téléphone ; 🗑 les range dans les archives (jamais perdues sans le vouloir)
    private val chatsFile get() = File(app.filesDir, "chats.json")
    private val archiveFile get() = File(app.filesDir, "archive.json")
    private var chatsDirty = false

    private fun msgsToJson(l: List<Msg>) = JSONArray().apply {
        for (m in l) put(JSONArray().put(m.mine ?: JSONObject.NULL).put(m.text).put(m.time).put(m.mid ?: JSONObject.NULL).put(m.seen))
    }

    private fun msgsFromJson(a: JSONArray?): MutableList<Msg> {
        val out = mutableListOf<Msg>()
        for (i in 0 until (a?.length() ?: 0)) {
            val x = a!!.optJSONArray(i) ?: continue
            val mine = if (x.isNull(0)) null else x.optBoolean(0)
            out.add(Msg(mine, x.optString(1), x.optString(2), if (x.isNull(3)) null else x.optString(3)).also { it.seen = x.optBoolean(4) })
        }
        return out
    }

    private fun readJson(f: File) = runCatching { JSONObject(f.readText()) }.getOrNull() ?: JSONObject()

    private fun writeJson(f: File, o: JSONObject) {
        runCatching {
            val tmp = File(f.path + ".tmp")
            tmp.writeText(o.toString())
            tmp.renameTo(f)  // écrit d'un bloc : jamais de fichier à moitié écrit
        }
    }

    private fun loadChats() {
        val o = readJson(chatsFile)
        for (who in o.keys()) chats[who] = msgsFromJson(o.optJSONArray(who))
    }

    private fun saveChatsSoon() {
        if (chatsDirty) return
        chatsDirty = true
        main.postDelayed({
            chatsDirty = false
            val o = JSONObject()
            for ((who, l) in chats) if (l.isNotEmpty()) o.put(who, msgsToJson(l))
            writeJson(chatsFile, o)
        }, 1500)
    }

    fun archiveChat(who: String) {
        val l = chats.remove(who) ?: return
        val a = readJson(archiveFile)
        a.put(newId(), JSONObject().put("who", who).put("at", SimpleDateFormat("dd/MM/yyyy HH:mm", Locale.FRANCE).format(Date()))
            .put("msgs", msgsToJson(l)))
        writeJson(archiveFile, a)
        unread.remove(who)
        saveChatsSoon()
        refresh()
    }

    /** (id, pseudo, date, nombre de messages), les plus récentes d'abord. */
    fun archives(): List<List<String>> {
        val a = readJson(archiveFile)
        return a.keys().asSequence().map { id ->
            val e = a.optJSONObject(id) ?: JSONObject()
            listOf(id, e.optString("who"), e.optString("at"), (e.optJSONArray("msgs")?.length() ?: 0).toString())
        }.sortedByDescending { it[2].split(" ").let { d -> d[0].split("/").reversed().joinToString("") + d.getOrElse(1) { "" } } }.toList()
    }

    fun archiveText(id: String): String {
        val e = readJson(archiveFile).optJSONObject(id) ?: return ""
        val who = e.optString("who")
        return msgsFromJson(e.optJSONArray("msgs")).joinToString("\n\n") { m ->
            "${m.time} — " + when (m.mine) { true -> "moi"; false -> who; null -> "•" } + " : " + m.text
        }
    }

    fun restoreArchive(id: String) {
        val a = readJson(archiveFile)
        val e = a.optJSONObject(id) ?: return
        val who = e.optString("who")
        chats[who] = (msgsFromJson(e.optJSONArray("msgs")) + chats[who].orEmpty()).toMutableList()
        a.remove(id)
        writeJson(archiveFile, a)
        saveChatsSoon()
        refresh()
    }

    fun deleteArchive(id: String) {
        val a = readJson(archiveFile)
        a.remove(id)
        writeJson(archiveFile, a)
    }

    // ---- fichiers partagés sur le profil : qui ouvre mon profil les télécharge, tant que ce téléphone est en ligne
    private val myShares: JSONObject get() = runCatching { JSONObject(prefs.getString("shares", "{}") ?: "{}") }.getOrNull() ?: JSONObject()
    private val shareWaits = HashMap<String, (JSONArray?) -> Unit>()  // demande -> écran qui attend la liste
    private val dlReqs = HashMap<String, String>()  // demande de téléchargement -> propriétaire (son envoi est accepté tout seul)

    private fun sizeOf(uri: Uri): Long = runCatching {
        app.contentResolver.query(uri, arrayOf(OpenableColumns.SIZE), null, null, null)?.use {
            if (it.moveToFirst() && !it.isNull(0)) it.getLong(0) else -1L
        } ?: -1L
    }.getOrDefault(-1L)

    fun addShare(uri: Uri) {
        runCatching { app.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        var name = "fichier"
        runCatching {
            app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
                if (it.moveToFirst()) name = it.getString(0) ?: name
            }
        }
        val o = myShares
        if (o.length() >= 200 || o.keys().asSequence().any { o.optJSONObject(it)?.optString("uri") == uri.toString() }) return
        o.put(newId(), JSONObject().put("uri", uri.toString()).put("name", name))
        prefs.edit().putString("shares", o.toString()).apply()
    }

    fun removeShare(sid: String) {
        val o = myShares
        o.remove(sid)
        prefs.edit().putString("shares", o.toString()).apply()
    }

    /** (sid, libellé) de mes fichiers partagés. */
    fun myShareList(): List<Pair<String, String>> {
        val o = myShares
        return o.keys().asSequence().map { sid ->
            val e = o.optJSONObject(sid) ?: JSONObject()
            val size = sizeOf(Uri.parse(e.optString("uri")))
            sid to "${e.optString("name")} — " + (if (size >= 0) human(size) else "introuvable")
        }.toList()
    }

    private fun shareItems(): JSONArray {
        val o = myShares
        val out = JSONArray()
        for (sid in o.keys()) {
            val e = o.optJSONObject(sid) ?: continue
            val size = sizeOf(Uri.parse(e.optString("uri")))
            if (size >= 0) out.put(JSONObject().put("sid", sid).put("name", e.optString("name")).put("size", size))
        }
        return out
    }

    /** Liste des fichiers partagés de [who] ; [done] reçoit null si pas de réponse (hors ligne, version ancienne). */
    fun requestShares(who: String, done: (JSONArray?) -> Unit) {
        val c = client ?: return done(null)
        val rid = newId()
        shareWaits[rid] = done
        Thread { runCatching { c.sharesGet(who, rid) } }.start()
        main.postDelayed({ shareWaits.remove(rid)?.invoke(null) }, 10_000)
    }

    fun downloadShare(who: String, sid: String, name: String): Boolean {
        val c = client ?: return false
        if (who !in users) return false
        val rid = newId()
        dlReqs[rid] = who
        Thread { runCatching { c.shareDl(who, sid, rid) } }.start()
        addMsg(who, null, "⬇ demande de $name envoyée…")
        refresh()
        return true
    }

    private fun serveShare(m: JSONObject) {
        val e = myShares.optJSONObject(m.optString("sid")) ?: return  // jamais un autre fichier que ceux partagés
        val rid = m.optString("rid").takeIf { FID_RE.matches(it) } ?: return
        val to = m.optString("from")
        val size = sizeOf(Uri.parse(e.optString("uri")))
        if (size < 0) return
        val fid = newId()
        jobs[fid] = JSONObject().put("to", to).put("uri", e.optString("uri")).put("name", e.optString("name")).put("size", size).put("rid", rid)
        saveJobs()
        transfers[fid] = Transfer("→ $to : ${e.optString("name")} (${human(size)}) — partagé", false).also { it.total = size }
        startJob(fid)
    }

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
                for (id in awaiting.toList()) {  // offre envoyée à quelqu'un qui est parti : perdue, on la refera
                    val to = jobOf[id]?.let { jobs[it] }?.optString("to") ?: continue
                    if (to !in users) jobStopped(id, "$to n'est pas en ligne")
                }
                resumeJobs()  // quelqu'un revient en ligne : ses envois en pause repartent
            }
            "profile" -> decodeAvatar(m.optString("avatar"))?.let { photos[m.optString("nick")] = it }
            "chat" -> {
                val who = m.optString("from")
                val text = m.optString("text")
                addMsg(who, false, text)
                m.optString("mid").takeIf { it.isNotEmpty() }?.let { unseen.getOrPut(who) { mutableListOf() }.add(it) }
                if (visibleChat == who && ui != null) markSeen(who)
                if (visibleChat != who) {
                    unread[who] = (unread[who] ?: 0) + 1
                    notify(who.hashCode(), who, text, who)
                }
            }
            "shares_get" -> {
                val c = client
                val rid = m.optString("rid")
                if (c != null && FID_RE.matches(rid)) { val items = shareItems(); val to = m.optString("from"); Thread { runCatching { c.shares(to, rid, items) } }.start() }
            }
            "shares" -> shareWaits.remove(m.optString("rid"))?.invoke(m.optJSONArray("list") ?: JSONArray())
            "share_dl" -> serveShare(m)
            "chat_gone" -> addMsg(m.optString("who"), null, "${m.optString("who")} n'est plus connecté : message non remis")
            "seen" -> {
                val ids = m.optJSONArray("ids")?.let { a -> (0 until a.length()).map { a.optString(it) }.toSet() } ?: emptySet()
                chats[m.optString("from")]?.forEach { if (it.mine == true && it.mid in ids) it.seen = true }
                saveChatsSoon()
            }
            "offer" -> if (!tryResume(m)) {
                val rid = m.optString("rid")
                if (FID_RE.matches(rid) && dlReqs[rid] == m.optString("from")) {
                    // fichier partagé que j'ai demandé moi-même : pas de question, il va dans Téléchargements/BUAKELA NGAI
                    dlReqs.remove(rid)
                    addMsg(m.optString("from"), null, "⬇ ${safeName(m)} (${human(m.optLong("size"))}) — téléchargement vers Téléchargements/BUAKELA NGAI")
                    answerOffer(m, true)
                    return
                }
                offers[m.optString("id")] = m
                val who = m.optString("from")
                val what = "${safeName(m)} (${human(m.optLong("size"))})"
                addMsg(who, null, "📎 $who propose $what")
                val ask = askOffer
                if (ask != null) ask(m) else notifyOffer(m, who, what)
            }
            "decline" -> {
                val fid = jobOf[m.optString("id")]
                if (fid != null) dropJob(fid)
                transfers[fid ?: m.optString("id")]?.let { it.state = "fail"; it.info = "refusé par ${m.optString("from")}" }
                updateLocks()
            }
            "gone" -> {
                if (!jobStopped(m.optString("id"), "${m.optString("who")} n'est pas en ligne"))
                    transfers[m.optString("id")]?.let { it.state = "fail"; it.info = "${m.optString("who")} n'est pas connecté" }
                updateLocks()
            }
            "progress" -> progress(m)
            "accept" -> awaiting.remove(m.optString("id"))
            "disconnected" -> {
                for (id in awaiting.toList()) jobStopped(id, "connexion perdue")  // offres mortes avec la connexion
                client = null
                users.clear()
                status = "Déconnecté — reconnexion…"
            }
        }
        refresh()
    }

    // Envois gardés sur le téléphone (survivent à la fermeture) : fid -> {to, uri, name, size}.
    // Destinataire absent ou coupure -> pause ; il revient -> reprise à l'octet près, sans rien redemander.
    private val jobs = mutableMapOf<String, JSONObject>()
    private val jobOf = mutableMapOf<String, String>()  // id de l'essai -> fid
    private val oidOf = mutableMapOf<String, String>()  // fid -> id de l'essai
    private val awaiting = mutableSetOf<String>()  // essais d'envoi pas encore acceptés (à refaire si l'autre disparaît)
    private val recvKey = mutableMapOf<String, String>()  // id de l'essai reçu -> ligne (une seule ligne par fichier)
    private const val RETRY_DELAY_MS = 3000L
    private val FID_RE = Regex("^[0-9a-f]{32}$")

    private fun saveJobs() = prefs.edit().putString("outbox", JSONObject(jobs as Map<*, *>).toString()).apply()

    private fun loadJobs() {
        val o = runCatching { JSONObject(prefs.getString("outbox", "{}") ?: "{}") }.getOrNull() ?: return
        for (fid in o.keys()) {
            val j = o.optJSONObject(fid) ?: continue
            jobs[fid] = j
            transfers[fid] = Transfer("→ ${j.optString("to")} : ${j.optString("name")} (${human(j.optLong("size"))})", false)
                .also { it.total = j.optLong("size"); it.state = "pause"; it.info = "⏸ en attente de ${j.optString("to")}" }
        }
    }

    private fun pause(fid: String, why: String) {
        transfers[fid]?.let { it.state = "pause"; it.info = "⏸ en pause — $why. Reprise automatique dès que possible." }
        updateLocks()
    }

    private fun startJob(fid: String) {
        val job = jobs[fid] ?: return
        if (fid in oidOf) return
        val to = job.getString("to")
        val c = client
        if (c == null || to !in users) { pause(fid, "$to n'est pas en ligne"); refresh(); return }
        val uri = Uri.parse(job.getString("uri"))
        val o = Outgoing(to, job.getString("name"), job.getLong("size")) {
            app.contentResolver.openInputStream(uri) ?: throw IOException("fichier introuvable")
        }
        oidOf[fid] = ""  // réservé pendant l'envoi de l'offre
        transfers[fid]?.let { it.state = "wait"; it.info = "en attente d'acceptation…" }
        Thread {
            val id = runCatching { c.offer(o, fid, job.optString("rid").takeIf { FID_RE.matches(it) }) }.getOrNull()
            main.post {
                if (id == null) { oidOf.remove(fid); pause(fid, "connexion perdue") }
                else { oidOf[fid] = id; jobOf[id] = fid; awaiting.add(id) }
                refresh()
            }
        }.start()
    }

    /** Coupure ou absence : pause puis nouvel essai (tout de suite si l'autre est toujours là). */
    private fun jobStopped(id: String, why: String): Boolean {
        awaiting.remove(id)
        val fid = jobOf.remove(id) ?: return false
        oidOf.remove(fid)
        if (fid in jobs) {
            pause(fid, why)
            main.postDelayed({ startJob(fid) }, RETRY_DELAY_MS)
        }
        return true
    }

    private fun resumeJobs() {
        for (fid in jobs.keys.toList()) if (fid !in oidOf && jobs[fid]?.optString("to") in users) startJob(fid)
    }

    private fun dropJob(fid: String) {
        jobs.remove(fid); saveJobs()
        oidOf.remove(fid)?.let { jobOf.remove(it) }
    }

    fun isJob(key: String) = key in jobs

    /** Bouton ✕ sur un envoi : on l'abandonne. */
    fun cancelJob(fid: String) {
        if (fid !in jobs) return
        dropJob(fid)
        transfers[fid]?.let { it.state = "fail"; it.info = "annulé" }
        updateLocks(); refresh()
    }

    // Réceptions à reprendre : fid -> {from, uri, size} (fichier en cours dans Téléchargements)
    private fun inbox() = runCatching { JSONObject(prefs.getString("inbox", "{}") ?: "{}") }.getOrNull() ?: JSONObject()
    private fun saveInbox(o: JSONObject) = prefs.edit().putString("inbox", o.toString()).apply()

    /** Même fichier qu'avant une coupure (identifiant secret) : on reprend sans redemander. */
    private fun tryResume(m: JSONObject): Boolean {
        val fid = m.optString("fid").takeIf { FID_RE.matches(it) } ?: return false
        val e = inbox().optJSONObject(fid) ?: return false
        if (e.optLong("size") != m.optLong("size")) return false  // l'identifiant secret suffit : le pseudo peut changer
        val uri = Uri.parse(e.optString("uri"))
        val have = runCatching { app.contentResolver.openFileDescriptor(uri, "r")?.use { it.statSize } }.getOrNull() ?: return false
        if (have < 0 || have > m.optLong("size")) return false
        val c = client ?: return false
        val id = m.optString("id")
        saving[id] = uri
        val key = "r:$fid"  // on continue sur la même ligne, pas une nouvelle en bas
        recvKey[id] = key
        val t = transfers[key] ?: Transfer("← ${m.optString("from")} : ${safeName(m)} (${human(m.optLong("size"))})", true)
        transfers[key] = t.also { it.total = m.optLong("size"); it.done = have; it.state = "run"; it.info = "reprise…" }
        c.accept(m, have) { app.contentResolver.openOutputStream(uri, "wa") ?: throw IOException("enregistrement impossible") }
        return true
    }

    private var wake: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null

    /** Tant que l'appli tourne : processeur et Wi-Fi restent éveillés, sinon Android coupe la connexion en veille
     *  et on disparaît d'« En ligne ». Coûte un peu de batterie : c'est le prix pour rester joignable. */
    @android.annotation.SuppressLint("WakelockTimeout")
    private fun updateLocks() {
        if (wake != null) return
        wake = app.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "buakela:connexion").apply { acquire() }
        @Suppress("DEPRECATION")
        wifi = (app.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager)
            .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "buakela:connexion").apply { acquire() }
    }

    private fun progress(m: JSONObject) {
        val id = m.optString("id")
        awaiting.remove(id)
        val key = jobOf[id] ?: recvKey[id] ?: id  // la ligne suit le fichier, pas l'essai
        val t = transfers[key] ?: return
        t.done = m.optLong("done"); t.total = m.optLong("total"); t.state = m.optString("state"); t.info = m.optString("info")
        if (t.state == "run") {
            val now = System.currentTimeMillis()
            if (t.t0 == 0L) { t.t0 = now; t.d0 = t.done }
            else if (now - t.t0 >= 2000) { t.speed = (t.done - t.d0) * 1000.0 / (now - t.t0); t.t0 = now; t.d0 = t.done }
        }
        updateLocks()
        if (jobOf.containsKey(id)) {
            if (t.state == "done") dropJob(key)
            else if (t.state == "fail") jobStopped(id, "coupé à ${if (t.total > 0) 100 * t.done / t.total else 0} %")
            return
        }
        val uri = saving[id] ?: return
        if (t.state == "done") {
            app.contentResolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            saving.remove(id)
            val inb = inbox()
            inb.keys().asSequence().toList().filter { inb.optJSONObject(it)?.optString("uri") == uri.toString() }.forEach { inb.remove(it) }
            saveInbox(inb)
            t.info = "dans Téléchargements/BUAKELA NGAI"
        } else if (t.state == "fail") {
            saving.remove(id)
            val inb = inbox()
            val kept = inb.keys().asSequence().any { inb.optJSONObject(it)?.optString("uri") == uri.toString() }
            if (kept) t.info = "⏸ interrompu — reprendra tout seul quand l'expéditeur renverra"
            else runCatching { app.contentResolver.delete(uri, null, null) } // pas de reprise possible : on ne garde pas
        }
    }

    fun addMsg(who: String, mine: Boolean?, text: String) {
        chats.getOrPut(who) { mutableListOf() }.add(Msg(mine, text, now()))
        saveChatsSoon()
    }

    fun sendChat(to: String, text: String): Boolean {
        val c = client ?: return false
        val mid = newId()
        Thread { runCatching { c.chat(to, text, mid) } }.start()
        chats.getOrPut(to) { mutableListOf() }.add(Msg(true, text, now(), mid))
        saveChatsSoon()
        refresh()
        return true
    }

    fun sendFile(to: String, uri: Uri) {
        runCatching { app.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        var name = "fichier"
        var size = -1L
        app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
            if (it.moveToFirst()) {
                name = it.getString(0) ?: name
                if (!it.isNull(1)) size = it.getLong(1)
            }
        }
        if (size < 0) return
        val fid = newId()
        jobs[fid] = JSONObject().put("to", to).put("uri", uri.toString()).put("name", name).put("size", size)
        saveJobs()
        transfers[fid] = Transfer("→ $to : $name (${human(size)})", false).also { it.total = size }
        addMsg(to, null, "📎 $name proposé")
        startJob(fid)
        refresh()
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
        m.optString("fid").takeIf { FID_RE.matches(it) }?.let { fid ->  // pour reprendre après une coupure
            saveInbox(inbox().put(fid, JSONObject().put("from", from).put("uri", uri.toString()).put("size", m.optLong("size"))))
        }
        val key = m.optString("fid").takeIf { FID_RE.matches(it) }?.let { "r:$it" } ?: id
        recvKey[id] = key
        transfers[key] = Transfer("← $from : $name (${human(m.optLong("size"))})", true).also { it.total = m.optLong("size") }
        c.accept(m, 0) { app.contentResolver.openOutputStream(uri) ?: throw IOException("enregistrement impossible") }
        refresh()
    }

    /** Nom venant du réseau : jamais de chemin. */
    /** Nom venu du réseau : sans chemin ni caractère invisible (pas de faux « photo.jpg » qui serait un .apk). */
    fun safeName(m: JSONObject) = m.optString("name", "fichier").substringAfterLast('/').substringAfterLast('\\')
        .filter { !Character.isISOControl(it) && Character.getType(it) != Character.FORMAT.toInt() }.trim().take(255)
        .ifBlank { "fichier" }

    private val DANGEROUS = setOf("apk", "exe", "bat", "cmd", "scr", "msi", "lnk", "ps1", "vbs", "js", "jar", "sh", "xapk", "apks")
    fun isDangerous(name: String) = name.substringAfterLast('.', "").lowercase() in DANGEROUS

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

    /** Amis (sur ce téléphone seulement) et vue choisie : "friends" ou "all". */
    val friends: Set<String> get() = prefs.getStringSet("friends", emptySet()) ?: emptySet()
    var view: String
        get() = prefs.getString("view", "friends") ?: "friends"
        set(v) = prefs.edit().putString("view", v).apply()

    fun toggleFriend(n: String) {
        val f = friends.toMutableSet()
        if (!f.remove(n)) f.add(n)
        prefs.edit().putStringSet("friends", f).apply()
    }

    /** Vue « Amis » : amis + qui nous a écrit. Sans amis : tout le monde. Puis filtre de recherche. */
    fun visibleUsers(query: String): List<String> {
        val f = friends
        val onlyFriends = view == "friends" && f.isNotEmpty()
        val q = query.trim().lowercase()
        // amis et gens avec qui on a discuté restent dans la liste, même hors ligne (l'historique est gardé)
        val talked = chats.filterValues { l -> l.any { it.mine != null } }.keys
        val offline = (f + talked).filter { it !in users && it != myNick && it != nick }
        return (users + offline).distinct().filter { (!onlyFriends || it in f || (unread[it] ?: 0) > 0) && (q.isEmpty() || q in it.lowercase()) }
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

    /** Proposition de fichier, appli en arrière-plan : on peut accepter ou refuser depuis la notification. */
    private fun notifyOffer(m: JSONObject, who: String, what: String) {
        val id = m.optString("id")
        fun action(act: String, label: String): Notification.Action {
            val i = Intent(app, OfferReceiver::class.java).setAction(act).putExtra("id", id)
            val pi = PendingIntent.getBroadcast(app, (act + id).hashCode(), i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            return Notification.Action.Builder(null, label, pi).build()
        }
        val warn = if (isDangerous(safeName(m))) "\n⚠ C'est un programme : n'acceptez que si vous l'attendiez." else ""
        notify(id.hashCode(), who, "veut vous envoyer $what$warn", who, listOf(action(OfferReceiver.ACCEPT, "Accepter"), action(OfferReceiver.DECLINE, "Refuser")))
    }

    fun notify(id: Int, title: String, text: String, openChat: String?, actions: List<Notification.Action> = emptyList()) {
        val i = Intent(app, MainActivity::class.java).putExtra("chat", openChat).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val pi = PendingIntent.getActivity(app, id, i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val b = Notification.Builder(app, CH_MSG)
            .setSmallIcon(R.drawable.ic_notif)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setContentIntent(pi)
        actions.forEach { b.addAction(it) }
        photos[title]?.let { b.setLargeIcon(it) }
        runCatching { app.getSystemService(NotificationManager::class.java).notify(id, b.build()) } // refusé si notifications coupées
    }

    /** À chaque retour sur l'appli (au plus toutes les 10 min) : l'appli reste ouverte en fond, sinon on ne verrait jamais la mise à jour. */
    fun checkUpdateSoon() {
        if (System.currentTimeMillis() - lastUpdateCheck < 10 * 60_000L) return
        Thread({ checkUpdate() }, "buakela-maj2").apply { isDaemon = true }.start()
    }

    private fun checkUpdate() {
        lastUpdateCheck = System.currentTimeMillis()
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
                    main.post {
                        if (updateTag != tag) notify(UPDATE_NOTIF, "Mise à jour BUAKELA NGAI", "Version $tag disponible — touchez pour l'installer", null)
                        updateUrl = url; updateTag = tag; refresh()
                    }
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
