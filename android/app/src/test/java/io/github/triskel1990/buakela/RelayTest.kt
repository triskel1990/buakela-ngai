package io.github.triskel1990.buakela

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.net.Socket
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.random.Random

/** Le relais Android (un téléphone serveur), en local : liste, messages, fichier, reconnexion du même appareil. */
class RelayTest {
    private fun waitFor(q: LinkedBlockingQueue<JSONObject>, pred: (JSONObject) -> Boolean): JSONObject {
        val end = System.currentTimeMillis() + 30_000
        while (System.currentTimeMillis() < end) {
            val m = q.poll(300, TimeUnit.MILLISECONDS) ?: continue
            if (pred(m)) return m
        }
        throw AssertionError("délai dépassé")
    }

    private fun names(m: JSONObject) = m.getJSONArray("list").let { l -> (0 until l.length()).map { l.getString(it) } }

    @Test
    fun telephoneServeur() {
        val r = Relay().start()
        assertEquals(r.instance, serverId("127.0.0.1", r.port))
        assertNull(serverId("127.0.0.1", 9, 1000))
        val qa = LinkedBlockingQueue<JSONObject>()
        val qb = LinkedBlockingQueue<JSONObject>()
        val a = Client("127.0.0.1", r.port, "A‮") { qa.put(it) }  // caractère caché retiré du pseudo
        val b = Client("127.0.0.1", r.port, "B", "b".repeat(32)) { qb.put(it) }
        waitFor(qa) { it.optString("t") == "users" && names(it) == listOf("A", "B") }

        a.chat("B", "salut 👋")
        assertEquals("salut 👋", waitFor(qb) { it.optString("t") == "chat" }.getString("text"))

        val data = Random(3).nextBytes(3_000_000)
        val id = a.offer(Outgoing("B", "../x.bin", data.size.toLong()) { ByteArrayInputStream(data) })
        val off = waitFor(qb) { it.optString("t") == "offer" }
        assertEquals("x.bin", off.getString("name"))
        val sink = ByteArrayOutputStream()
        b.accept(off) { sink }
        // même réseau local : le fichier va directement de A à B, sans passer par le serveur
        assertEquals(LAN_INFO, waitFor(qa) { it.optString("t") == "progress" && it.optString("id") == id }.getString("info"))
        assertEquals(LAN_INFO, waitFor(qb) { it.optString("t") == "progress" }.getString("info"))
        assertEquals("done", waitFor(qa) { it.optString("t") == "progress" && it.optString("id") == id && it.optString("state") != "run" }.getString("state"))
        waitFor(qb) { it.optString("t") == "progress" && it.optString("state") == "done" }
        assertArrayEquals(data, sink.toByteArray())

        // B revient (même appareil) avant que l'ancienne liaison soit morte : pas de « B (2) »
        val qb2 = LinkedBlockingQueue<JSONObject>()
        Client("127.0.0.1", r.port, "B", "b".repeat(32)) { qb2.put(it) }
        assertEquals("B", waitFor(qb2) { it.optString("t") == "welcome" }.getString("nick"))
        waitFor(qb) { it.optString("t") == "disconnected" }

        // message géant : seule cette connexion est coupée
        Socket("127.0.0.1", r.port).use { s ->
            s.getOutputStream().write("{\"t\":\"hello\",\"nick\":\"pirate\"}\n".toByteArray())
            runCatching { s.getOutputStream().write(ByteArray(300_000) { 'x'.code.toByte() }) }
        }
        a.chat("B", "toujours là")
        assertEquals("toujours là", waitFor(qb2) { it.optString("t") == "chat" }.getString("text"))
        r.close()
    }
}
