package io.github.triskel1990.buakela

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.IOException
import java.io.InputStream
import java.io.InputStreamReader
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URL
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Même protocole que le client Python (transfert.py). Aucune dépendance Android : testable sur un PC. */
const val DIRECTORY = "https://ntfy.sh/buakela-ngai-3112fcbcaf9aa8e4"
const val CHAT_MAX = 4000
private const val CHUNK = 256 * 1024
private const val PAIR_TIMEOUT_S = 60L
private val ADDR_RE = Regex("^[\\w.-]+:\\d{1,5}$")

/** Adresse du serveur publiée dans l'annuaire (validée : elle vient d'internet). */
fun lookupAddress(): Pair<String, Int> {
    val c = URL("$DIRECTORY/json?poll=1&since=12h").openConnection() as HttpURLConnection
    c.connectTimeout = 10_000
    c.readTimeout = 10_000
    val lines = try { c.inputStream.bufferedReader().use { it.readLines() } } finally { c.disconnect() }
    val msgs = lines.filter { it.isNotBlank() }
        .mapNotNull { runCatching { JSONObject(it).optString("message").trim() }.getOrNull() }
        .filter { ADDR_RE.matches(it) }
    val last = msgs.lastOrNull() ?: throw IOException("serveur éteint (aucune adresse publiée)")
    val i = last.lastIndexOf(':')
    return last.substring(0, i) to last.substring(i + 1).toInt()
}

/** Fichier proposé : nom, taille, et de quoi l'ouvrir (au début). */
class Outgoing(val to: String, val name: String, val size: Long, val open: () -> InputStream)

/** Connexion au serveur. [onEvent] est appelé depuis des threads réseau, avec les mêmes messages que le client Python
 *  (welcome, users, chat, chat_gone, profile, offer, decline, gone, progress, disconnected). */
class Client(val host: String, val port: Int, nick: String, private val onEvent: (JSONObject) -> Unit) {
    private val sock = Socket()
    private val out: OutputStream
    private val wlock = Any()
    @Volatile var nick: String = nick
        private set
    private val pending = ConcurrentHashMap<String, Outgoing>()
    private val signals = ConcurrentHashMap<String, LinkedBlockingQueue<JSONObject>>()

    init {
        sock.connect(InetSocketAddress(host, port), 10_000)
        sock.tcpNoDelay = true
        out = sock.getOutputStream()
        send(JSONObject().put("t", "hello").put("nick", nick))
        Thread({ reader() }, "buakela-lecteur").apply { isDaemon = true }.start()
    }

    private fun send(o: JSONObject) {
        val b = (o.toString() + "\n").toByteArray(Charsets.UTF_8)
        synchronized(wlock) { out.write(b); out.flush() }
    }

    private fun reader() {
        try {
            val r = BufferedReader(InputStreamReader(sock.getInputStream(), Charsets.UTF_8))
            while (true) {
                val line = r.readLine() ?: break
                val m = runCatching { JSONObject(line) }.getOrNull() ?: continue
                val t = m.optString("t")
                val id = m.optString("id")
                if (t == "welcome") nick = m.optString("nick", nick)
                if (t == "accept") {
                    val o = pending.remove(id)
                    if (o != null) Thread({ sendFlow(m, o) }, "buakela-envoi").apply { isDaemon = true }.start()
                }
                if (t == "p2p" || t == "relay") {
                    signals[id]?.put(m)
                    continue
                }
                if (t == "decline" || t == "gone") pending.remove(id)
                onEvent(m)
            }
        } catch (_: IOException) {
        }
        onEvent(JSONObject().put("t", "disconnected"))
    }

    fun close() = runCatching { sock.close() }

    fun chat(to: String, text: String) = send(JSONObject().put("t", "chat").put("to", to).put("text", text.take(CHAT_MAX)))

    fun setAvatar(b64: String) = send(JSONObject().put("t", "profile").put("avatar", b64))

    fun decline(id: String, to: String) = send(JSONObject().put("t", "decline").put("id", id).put("to", to))

    fun offer(o: Outgoing): String {
        val id = UUID.randomUUID().toString().replace("-", "")
        pending[id] = o
        send(JSONObject().put("t", "offer").put("id", id).put("to", o.to).put("name", o.name).put("size", o.size))
        return id
    }

    private fun progress(id: String, done: Long, total: Long, state: String, info: String = "") =
        onEvent(JSONObject().put("t", "progress").put("id", id).put("done", done).put("total", total)
            .put("state", state).put("info", info))

    private fun dataSock(id: String, role: String): Socket {
        val d = Socket()
        d.connect(InetSocketAddress(host, port), 10_000)
        d.soTimeout = (PAIR_TIMEOUT_S * 1000).toInt()
        d.getOutputStream().write((JSONObject().put("t", "data").put("id", id).put("role", role).toString() + "\n").toByteArray())
        return d
    }

    /** Expéditeur : on passe toujours par le serveur (pas de mode direct sur Android pour l'instant). */
    private fun sendFlow(m: JSONObject, o: Outgoing) {
        val id = m.getString("id")
        var offset = m.optLong("offset", 0)
        if (offset < 0 || offset > o.size) offset = 0 // valeur reçue du réseau : on ne lui fait pas confiance
        var sent = offset
        try {
            send(JSONObject().put("t", "relay").put("id", id).put("to", m.getString("from")))
            dataSock(id, "send").use { d ->
                o.open().use { inp ->
                    var skip = offset
                    while (skip > 0) {
                        val n = inp.skip(skip)
                        if (n <= 0) throw IOException("fichier plus court que prévu")
                        skip -= n
                    }
                    val buf = ByteArray(CHUNK)
                    val dout = d.getOutputStream()
                    var last = 0L
                    while (true) {
                        val n = inp.read(buf)
                        if (n < 0) break
                        dout.write(buf, 0, n)
                        sent += n
                        if (System.currentTimeMillis() - last > 200) {
                            last = System.currentTimeMillis()
                            progress(id, sent, o.size, "run")
                        }
                    }
                    dout.flush()
                    d.shutdownOutput()
                    val ack = d.getInputStream().readNBytesCompat(2)
                    if (ack.contentEquals("OK".toByteArray())) progress(id, sent, o.size, "done")
                    else progress(id, sent, o.size, "fail", "le destinataire n'a pas tout reçu")
                }
            }
        } catch (e: IOException) {
            progress(id, sent, o.size, "fail", e.message ?: "erreur réseau")
        }
    }

    /** Destinataire : on n'annonce aucune adresse directe, l'expéditeur passe donc par le serveur. */
    fun accept(offer: JSONObject, sink: () -> OutputStream) {
        val id = offer.getString("id")
        val q = LinkedBlockingQueue<JSONObject>()
        signals[id] = q
        Thread({ recvFlow(offer, q, sink) }, "buakela-reception").apply { isDaemon = true }.start()
    }

    private fun recvFlow(offer: JSONObject, q: LinkedBlockingQueue<JSONObject>, sink: () -> OutputStream) {
        val id = offer.getString("id")
        val total = offer.getLong("size")
        var got = 0L
        try {
            send(JSONObject().put("t", "accept").put("id", id).put("to", offer.getString("from"))
                .put("offset", 0).put("cands", JSONArray()))
            var msg = q.poll(PAIR_TIMEOUT_S, TimeUnit.SECONDS) ?: throw IOException("délai dépassé")
            if (msg.optString("t") == "p2p") msg = q.poll(PAIR_TIMEOUT_S, TimeUnit.SECONDS) ?: throw IOException("délai dépassé")
            if (msg.optString("t") != "relay") throw IOException("négociation impossible")
            dataSock(id, "recv").use { d ->
                sink().use { f ->
                    val inp = d.getInputStream()
                    val buf = ByteArray(CHUNK)
                    var last = 0L
                    while (got < total) {
                        val n = inp.read(buf, 0, minOf(buf.size.toLong(), total - got).toInt())
                        if (n < 0) break
                        f.write(buf, 0, n)
                        got += n
                        if (System.currentTimeMillis() - last > 200) {
                            last = System.currentTimeMillis()
                            progress(id, got, total, "run")
                        }
                    }
                    f.flush()
                }
                if (got == total) d.getOutputStream().write("OK".toByteArray())
            }
            if (got != total) throw IOException("transfert interrompu")
            progress(id, got, total, "done")
        } catch (e: Exception) {
            progress(id, got, total, "fail", e.message ?: "erreur réseau")
        } finally {
            signals.remove(id)
        }
    }
}

private fun InputStream.readNBytesCompat(n: Int): ByteArray {
    val b = ByteArray(n)
    var got = 0
    while (got < n) {
        val r = read(b, got, n - got)
        if (r < 0) break
        got += r
    }
    return b.copyOf(got)
}

/** "v1.10.0" > "1.9.9" */
fun versionTuple(tag: String): List<Int> =
    tag.trimStart('v', 'V').split(".").map { it.toIntOrNull() ?: return emptyList() }

fun isNewer(tag: String, current: String): Boolean {
    val a = versionTuple(tag)
    val b = versionTuple(current)
    for (i in 0 until maxOf(a.size, b.size)) {
        val x = a.getOrElse(i) { 0 }
        val y = b.getOrElse(i) { 0 }
        if (x != y) return x > y
    }
    return false
}
