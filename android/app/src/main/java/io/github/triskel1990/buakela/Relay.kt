package io.github.triskel1990.buakela

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

private const val MAX_CONNS = 300
private const val MAX_OFFERS = 2000
private const val HELLO_TIMEOUT_MS = 15_000
private const val DATA_IDLE_MS = 300_000
private const val AVATAR_MAX = 60_000

/** Retire les caractères invisibles/de contrôle (un pseudo ou un nom de fichier ne peut rien cacher). */
internal fun cleanText(s: String, limit: Int): String {
    val sb = StringBuilder()
    s.codePoints().forEach { cp ->
        when (Character.getType(cp).toByte()) {
            Character.CONTROL, Character.FORMAT, Character.PRIVATE_USE, Character.UNASSIGNED, Character.SURROGATE -> {}
            else -> sb.appendCodePoint(cp)
        }
    }
    return sb.toString().trim().take(limit)
}

internal fun safeFileName(name: String) =
    cleanText(name.substringAfterLast('/').substringAfterLast('\\'), 200).trimStart('.').ifEmpty { "fichier" }

private fun sendJson(out: OutputStream, wlock: Any, o: JSONObject) {
    val b = (o.toString() + "\n").toByteArray(Charsets.UTF_8)
    synchronized(wlock) { out.write(b); out.flush() }
}

/** Serveur relais : même protocole que Relay dans transfert.py. N'importe quel appareil peut faire le lien,
 *  il n'écoute qu'en local (127.0.0.1) : internet n'y arrive que par le tunnel. */
class Relay(port: Int = 0) {
    private val srv = ServerSocket().apply { reuseAddress = true; bind(InetSocketAddress("127.0.0.1", port)) }
    val port: Int get() = srv.localPort
    val instance = newId()

    private class User(val sock: Socket, val out: OutputStream, val wlock: Any)
    private class Waiting(val role: String, val sock: Socket, val inp: InputStream, val latch: CountDownLatch)

    private val lock = Any()
    private val users = HashMap<String, User>()
    private val offers = LinkedHashMap<String, Pair<String, String>>()  // id -> (expéditeur, destinataire)
    private val accepted = HashSet<String>()  // offres acceptées : leur coupure est gérée par le transfert lui-même
    private val waiting = HashMap<String, Waiting>()
    private val avatars = HashMap<String, String>()
    private val devs = HashMap<String, String?>()
    private val conns = AtomicInteger(0)
    @Volatile private var closed = false

    fun start(): Relay {
        Thread({ serve() }, "relais").apply { isDaemon = true }.start()
        return this
    }

    fun close() {
        closed = true
        runCatching { srv.close() }
        synchronized(lock) { users.values.toList() }.forEach { runCatching { it.sock.close() } }
    }

    private fun serve() {
        while (!closed) {
            val c = try { srv.accept() } catch (e: IOException) { if (closed) return; Thread.sleep(50); continue }
            if (conns.incrementAndGet() > MAX_CONNS) {
                conns.decrementAndGet(); runCatching { c.close() }; continue
            }
            Thread({ try { handle(c) } finally { conns.decrementAndGet() } }, "relais-client").apply { isDaemon = true }.start()
        }
    }

    private fun handle(c: Socket) {
        val inp: InputStream
        val first: JSONObject
        try {
            c.tcpNoDelay = true
            inp = BufferedInputStream(c.getInputStream(), 64 * 1024)
            c.soTimeout = HELLO_TIMEOUT_MS
            first = JSONObject(readLineBounded(inp) ?: throw IOException("vide"))
            c.soTimeout = 0
        } catch (e: Exception) {
            runCatching { c.close() }; return
        }
        when (first.optString("t")) {
            "hello" -> control(c, inp, first)
            "data" -> data(c, inp, first)
            "ping" -> {  // « un serveur BUAKELA tourne-t-il ici ? »
                runCatching { sendJson(c.getOutputStream(), Any(), JSONObject().put("t", "pong").put("id", instance).put("kind", "phone")) }
                runCatching { c.close() }
            }
            else -> runCatching { c.close() }
        }
    }

    private fun control(c: Socket, inp: InputStream, hello: JSONObject) {
        val base = cleanText(hello.optString("nick"), 32).ifEmpty { "anonyme" }
        val dev = hello.optString("dev").takeIf { ID_RE.matches(it) }
        val out = try { c.getOutputStream() } catch (e: IOException) { return }
        val wl = Any()
        var stale: Socket? = null
        var dropped: List<Triple<String, String, String>> = emptyList()
        val nick: String
        synchronized(lock) {
            if (dev != null && users.containsKey(base) && devs[base] == dev) {
                // le même appareil revient (réseau coupé) avant que l'ancienne liaison soit morte : il reprend sa place
                stale = users.remove(base)!!.sock
                dropped = dropOffers(base)
            }
            var n = base
            var k = 2
            while (users.containsKey(n)) { n = "$base ($k)"; k++ }
            nick = n
            users[nick] = User(c, out, wl)
            devs[nick] = dev
        }
        stale?.let { s -> runCatching { s.shutdownInput() }; runCatching { s.close() } }
        tellGone(dropped)
        try {
            sendJson(out, wl, JSONObject().put("t", "welcome").put("nick", nick))
            Thread({ pinger(c, out, wl) }, "relais-relance").apply { isDaemon = true }.start()
            broadcastUsers()
            for ((who, av) in synchronized(lock) { avatars.toList() })
                sendJson(out, wl, JSONObject().put("t", "profile").put("nick", who).put("avatar", av))
            var kaSeen = false
            while (true) {
                val line = readLineBounded(inp) ?: break
                val m = runCatching { JSONObject(line) }.getOrNull() ?: break
                if (m.optString("t") == "ka") {  // battement : on répond ; un client muet trop longtemps sera fermé
                    if (!kaSeen) { kaSeen = true; c.soTimeout = KA_DEAD_MS.toInt() }
                    sendJson(out, wl, JSONObject().put("t", "ka"))
                    continue
                }
                route(nick, m)
            }
        } catch (_: Exception) {
        } finally {
            var gone: List<Triple<String, String, String>> = emptyList()
            val mine = synchronized(lock) {
                (users[nick]?.sock === c).also {
                    if (it) {
                        users.remove(nick); avatars.remove(nick); devs.remove(nick)
                        gone = dropOffers(nick)
                    }
                }
            }
            runCatching { c.close() }
            if (mine) { broadcastUsers(); tellGone(gone) }
        }
    }

    /** Offres où nick est l'un des deux (appelé avec le verrou) -> (id, celui qui reste, nick). */
    private fun dropOffers(nick: String): List<Triple<String, String, String>> {
        val out = ArrayList<Triple<String, String, String>>()
        val it = offers.entries.iterator()
        while (it.hasNext()) {
            val e = it.next()
            val (a, b) = e.value
            if (a == nick || b == nick) {
                if (e.key !in accepted) out.add(Triple(e.key, if (a == nick) b else a, nick))
                accepted.remove(e.key); it.remove()
            }
        }
        return out
    }

    /** Sans ce message, l'expéditeur restait « en attente d'acceptation » et ne renvoyait jamais l'offre. */
    private fun tellGone(dropped: List<Triple<String, String, String>>) {
        for ((oid, other, who) in dropped) sendTo(other, JSONObject().put("t", "gone").put("id", oid).put("who", who))
    }

    /** Le serveur relance chaque client : un téléphone en veille est réveillé par le message et répond. */
    private fun pinger(c: Socket, out: OutputStream, wl: Any) {
        while (!closed) {
            Thread.sleep(KA_EVERY_MS)
            if (synchronized(lock) { users.values.none { it.sock === c } }) return
            try { sendJson(out, wl, JSONObject().put("t", "ka").put("q", 1)) } catch (e: IOException) { return }
        }
    }

    // shortcut: Java n'a pas de délai d'écriture (SO_SNDTIMEO) : un client qui ne lit plus peut bloquer un envoi ;
    // suffisant pour un petit groupe, passer à NIO si le relais d'un téléphone sert des centaines de personnes
    private fun sendTo(nick: String, o: JSONObject): Boolean {
        val u = synchronized(lock) { users[nick] } ?: return false
        return try { sendJson(u.out, u.wlock, o); true } catch (e: IOException) { runCatching { u.sock.close() }; false }
    }

    private fun broadcastUsers() {
        val (names, targets) = synchronized(lock) { users.keys.sorted() to users.values.toList() }
        val o = JSONObject().put("t", "users").put("list", JSONArray(names))
        targets.forEach { runCatching { sendJson(it.out, it.wlock, o) } }
    }

    private fun route(nick: String, msg: JSONObject) {
        val t = msg.optString("t")
        val to = msg.opt("to") as? String
        val oid = msg.opt("id") as? String
        when (t) {
            "profile" -> {
                val av = msg.opt("avatar") as? String ?: return
                if (av.length > AVATAR_MAX) return
                val targets = synchronized(lock) { avatars[nick] = av; users.keys.filter { it != nick } }
                targets.forEach { sendTo(it, JSONObject().put("t", "profile").put("nick", nick).put("avatar", av)) }
                return
            }
            "chat" -> {
                val text = msg.opt("text") as? String ?: return
                if (text.isBlank() || to == null) return
                val o = JSONObject().put("t", "chat").put("from", nick).put("text", text.take(CHAT_MAX))
                (msg.opt("mid") as? String)?.takeIf { ID_RE.matches(it) }?.let { o.put("mid", it) }  // accusé de lecture
                if (!sendTo(to, o)) sendTo(nick, JSONObject().put("t", "chat_gone").put("who", to))
                return
            }
            "shares_get", "shares", "share_dl" -> {  // fichiers partagés sur le profil (PC) : simple relais
                val rid = msg.opt("rid") as? String ?: return
                if (to == null || !ID_RE.matches(rid)) return
                val o = JSONObject().put("t", t).put("from", nick).put("rid", rid)
                if (t == "shares") {
                    val items = msg.optJSONArray("list") ?: return
                    val ok = JSONArray()
                    for (i in 0 until minOf(items.length(), 200)) {
                        val it = items.optJSONObject(i) ?: continue
                        val sid = it.opt("sid") as? String ?: continue
                        val size = it.opt("size")
                        if (!ID_RE.matches(sid) || (size !is Int && size !is Long) || (size as Number).toLong() < 0) continue
                        ok.put(JSONObject().put("sid", sid).put("name", safeFileName(it.optString("name"))).put("size", size))
                    }
                    o.put("list", ok)
                } else if (t == "share_dl") {
                    val sid = msg.opt("sid") as? String ?: return
                    if (!ID_RE.matches(sid)) return
                    o.put("sid", sid)
                }
                if (!sendTo(to, o) && t != "shares") sendTo(nick, JSONObject().put("t", "chat_gone").put("who", to))
                return
            }
            "seen" -> {
                val ids = msg.optJSONArray("ids") ?: return
                if (to == null) return
                val ok = JSONArray()
                for (i in 0 until minOf(ids.length(), 200)) (ids.opt(i) as? String)?.takeIf { ID_RE.matches(it) }?.let { ok.put(it) }
                if (ok.length() > 0) sendTo(to, JSONObject().put("t", "seen").put("from", nick).put("ids", ok))
                return
            }
        }
        if (t !in setOf("offer", "accept", "decline", "cancel", "p2p", "relay") || oid == null || !ID_RE.matches(oid) || to == null) return
        var m = msg
        if (t == "offer") {
            val size = msg.opt("size")
            if ((size !is Int && size !is Long) || (size as Number).toLong() < 0) return
            m = JSONObject(msg.toString()).put("name", safeFileName(msg.optString("name")))
            synchronized(lock) {
                if (users.containsKey(to)) {  // personne à prévenir : pas de tuyau ouvert pour rien
                    if (offers.size >= MAX_OFFERS) offers.keys.first().let { offers.remove(it); accepted.remove(it) }
                    offers[oid] = nick to to
                }
            }
        } else {
            val pair = synchronized(lock) { offers[oid] } ?: return
            if (nick != pair.first && nick != pair.second) return
        }
        if (t == "decline" || t == "cancel") synchronized(lock) { offers.remove(oid); accepted.remove(oid) }
        else if (t == "accept") synchronized(lock) { accepted.add(oid) }
        val fwd = JSONObject(m.toString()).put("from", nick)
        if (!sendTo(to, fwd)) sendTo(nick, JSONObject().put("t", "gone").put("id", oid).put("who", to))
    }

    private fun data(c: Socket, inp: InputStream, hdr: JSONObject) {
        val oid = hdr.optString("id")
        val role = hdr.optString("role")
        var other: Waiting? = null
        var mine: Waiting? = null
        synchronized(lock) {
            // l'id (aléatoire) n'est connu que des deux pairs ; le destinataire ouvre son canal avant même d'accepter
            if (!offers.containsKey(oid) || role !in setOf("send", "recv")) { runCatching { c.close() }; return }
            other = waiting.remove(oid)
            if (other == null) mine = Waiting(role, c, inp, CountDownLatch(1)).also { waiting[oid] = it }
            else { offers.remove(oid); accepted.remove(oid) }
        }
        val o = other
        if (o == null) {
            val w = mine!!
            if (!w.latch.await(PAIR_TIMEOUT_S, TimeUnit.SECONDS)) {
                synchronized(lock) { if (waiting[oid] === w) waiting.remove(oid) }
                runCatching { c.close() }
            }
            return  // l'autre thread fait le tuyau
        }
        o.latch.countDown()
        if (o.role == role) { runCatching { c.close() }; runCatching { o.sock.close() }; return }
        val sender = if (role == "send") Waiting(role, c, inp, o.latch) else o
        val receiver = if (role == "send") o else Waiting(role, c, inp, o.latch)
        sender.sock.soTimeout = DATA_IDLE_MS  // l'expéditeur doit envoyer sans cesse ; le destinataire attend la fin
        val back = Thread({ pipe(receiver.inp, sender.sock) }, "relais-retour").apply { isDaemon = true; start() }
        pipe(sender.inp, receiver.sock)
        back.join()
        runCatching { sender.sock.close() }; runCatching { receiver.sock.close() }
    }

    private fun pipe(src: InputStream, dst: Socket) {
        try {
            val out = dst.getOutputStream()
            val buf = ByteArray(CHUNK)
            while (true) {
                val n = src.read(buf)
                if (n < 0) break
                out.write(buf, 0, n)  // bloquant : contre-pression, mémoire constante
            }
            out.flush()
        } catch (_: IOException) {
        }
        runCatching { dst.shutdownOutput() }
    }
}
