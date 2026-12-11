package io.github.triskel1990.buakela

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume
import org.junit.Before
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.security.MessageDigest
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.random.Random

/** Contre le VRAI serveur Python (transfert.py --server) et un vrai client Python (android/interop_peer.py).
 *  Lancé par la CI avec RELAY_PORT ; ignoré sinon. */
class ProtocolTest {
    private val port = System.getenv("RELAY_PORT")?.toIntOrNull()

    @Before
    fun needRelay() = Assume.assumeTrue("RELAY_PORT absent : serveur Python non lancé", port != null)

    private fun waitFor(q: LinkedBlockingQueue<JSONObject>, timeoutS: Long = 90, pred: (JSONObject) -> Boolean): JSONObject {
        val end = System.currentTimeMillis() + timeoutS * 1000
        while (System.currentTimeMillis() < end) {
            val m = q.poll(500, TimeUnit.MILLISECONDS) ?: continue
            if (pred(m)) return m
        }
        throw AssertionError("délai dépassé")
    }

    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    @Test
    fun androidParleAuxPcEtAuxAutresAndroid() {
        val qa = LinkedBlockingQueue<JSONObject>()
        val qb = LinkedBlockingQueue<JSONObject>()
        val a = Client("127.0.0.1", port!!, "android-A") { qa.put(it) }
        val b = Client("127.0.0.1", port, "android-B") { qb.put(it) }
        waitFor(qa) { m ->
            m.optString("t") == "users" && m.getJSONArray("list").let { l -> (0 until l.length()).map { l.getString(it) } }
                .containsAll(listOf("android-B", "py-peer"))
        }

        // messagerie (accents + émoji)
        a.chat("android-B", "salut 👋 é")
        val m = waitFor(qb) { it.optString("t") == "chat" }
        assertEquals("android-A", m.getString("from"))
        assertEquals("salut 👋 é", m.getString("text"))

        // photo de profil
        a.setAvatar("iVBORw0KGgo=")
        waitFor(qb) { it.optString("t") == "profile" && it.optString("nick") == "android-A" && it.optString("avatar") == "iVBORw0KGgo=" }

        // fichier Android -> Android par le serveur, identique à l'octet près
        val data = Random(7).nextBytes(3_000_000)
        val id = a.offer(Outgoing("android-B", "test.bin", data.size.toLong()) { ByteArrayInputStream(data) })
        val off = waitFor(qb) { it.optString("t") == "offer" }
        assertEquals(id, off.getString("id"))
        val sink = ByteArrayOutputStream()
        b.accept(off) { sink }
        assertEquals("done", waitFor(qa) { it.optString("t") == "progress" && it.optString("id") == id && it.optString("state") != "run" }.getString("state"))
        waitFor(qb) { it.optString("t") == "progress" && it.optString("state") == "done" }
        assertArrayEquals(data, sink.toByteArray())

        // reprise après coupure : B a déjà le premier million d'octets, il ne reçoit que la suite
        val fid = "a".repeat(32)
        val idR = a.offer(Outgoing("android-B", "reprise.bin", data.size.toLong()) { ByteArrayInputStream(data) }, fid)
        val offR = waitFor(qb) { it.optString("t") == "offer" && it.optString("id") == idR }
        assertEquals(fid, offR.getString("fid"))
        val sinkR = ByteArrayOutputStream().apply { write(data, 0, 1_000_000) }
        b.accept(offR, 1_000_000) { sinkR }
        assertEquals("done", waitFor(qb) { it.optString("t") == "progress" && it.optString("id") == idR && it.optString("state") != "run" }.getString("state"))
        assertArrayEquals(data, sinkR.toByteArray())

        // refus
        val id2 = a.offer(Outgoing("android-B", "non.bin", 10) { ByteArrayInputStream(ByteArray(10)) })
        val off2 = waitFor(qb) { it.optString("t") == "offer" && it.optString("id") == id2 }
        b.decline(id2, off2.getString("from"))
        waitFor(qa) { it.optString("t") == "decline" && it.optString("id") == id2 }

        // Android -> PC (client Python) : le PC répond "reçu <sha256>"
        a.offer(Outgoing("py-peer", "vers_pc.bin", data.size.toLong()) { ByteArrayInputStream(data) })
        val ack = waitFor(qa) { it.optString("t") == "chat" && it.optString("from") == "py-peer" && it.optString("text").startsWith("reçu") }
        assertEquals("reçu ${sha(data)}", ack.getString("text"))

        // PC -> Android : le client Python envoie un fichier connu
        a.chat("py-peer", "envoie")
        val off3 = waitFor(qa) { it.optString("t") == "offer" && it.optString("from") == "py-peer" }
        val sink3 = ByteArrayOutputStream()
        a.accept(off3) { sink3 }
        val st = waitFor(qa) { it.optString("t") == "progress" && it.optString("id") == off3.getString("id") && it.optString("state") != "run" }
        assertEquals("done", st.getString("state"))
        val expected = ByteArray(256 * 4000) { (it % 256).toByte() }
        assertArrayEquals(expected, sink3.toByteArray())

        // message à quelqu'un d'absent
        a.chat("personne", "allo ?")
        assertEquals("personne", waitFor(qa) { it.optString("t") == "chat_gone" }.getString("who"))

        a.close(); b.close()
    }

    @Test
    fun versions() {
        assertTrue(isNewer("v1.10.0", "1.9.9"))
        assertTrue(!isNewer("v1.2.4", "1.2.4"))
        assertTrue(!isNewer("abc", "1.0.0"))
    }
}
