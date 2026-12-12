package io.github.triskel1990.buakela

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.random.Random

/** Téléphone <-> PC en direct sur le réseau local, contre un vrai client Python (INTEROP_PORT = relais Python local). */
class InteropLiveTest {
    private fun waitFor(q: LinkedBlockingQueue<JSONObject>, pred: (JSONObject) -> Boolean): JSONObject {
        val end = System.currentTimeMillis() + 60_000
        while (System.currentTimeMillis() < end) {
            val m = q.poll(300, TimeUnit.MILLISECONDS) ?: continue
            if (pred(m)) return m
        }
        throw AssertionError("délai dépassé")
    }

    @Test
    fun pcEtTelephoneEnDirect() {
        val port = System.getenv("INTEROP_PORT")?.toIntOrNull()
        assumeTrue(port != null)
        val q = LinkedBlockingQueue<JSONObject>()
        val k = Client("127.0.0.1", port!!, "Kt") { q.put(it) }
        // le client Python (Py) renvoie chaque fichier reçu : téléphone -> PC puis PC -> téléphone
        val data = Random(5).nextBytes(8_000_000)
        val id = k.offer(Outgoing("Py", "aller.bin", data.size.toLong()) { ByteArrayInputStream(data) })
        assertEquals(LAN_INFO, waitFor(q) { it.optString("t") == "progress" && it.optString("id") == id }.getString("info"))
        assertEquals("done", waitFor(q) { it.optString("t") == "progress" && it.optString("id") == id && it.optString("state") != "run" }.getString("state"))
        val off = waitFor(q) { it.optString("t") == "offer" }
        val sink = ByteArrayOutputStream()
        k.accept(off) { sink }
        assertEquals(LAN_INFO, waitFor(q) { it.optString("t") == "progress" && it.optString("id") == off.getString("id") }.getString("info"))
        assertEquals("done", waitFor(q) { it.optString("t") == "progress" && it.optString("id") == off.getString("id") && it.optString("state") != "run" }.getString("state"))
        assertArrayEquals(data, sink.toByteArray())
        k.close()
    }
}
