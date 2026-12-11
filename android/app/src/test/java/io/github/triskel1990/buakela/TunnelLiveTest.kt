package io.github.triskel1990.buakela

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Vrai tunnel internet : LIVE_TUNNEL=1 ./gradlew testDebugUnitTest --tests "*TunnelLiveTest*" */
class TunnelLiveTest {
    @Test
    fun relaisAndroidJoignableParInternet() {
        assumeTrue(System.getenv("LIVE_TUNNEL") == "1")
        val relay = Relay().start()
        val key = File.createTempFile("cle", "").apply { delete(); deleteOnExit() }
        val t = Tunnel(relay.port, key)
        val addr = t.open()
        println("ADRESSE=" + addr)
        val (h, p) = addr.substringBeforeLast(':') to addr.substringAfterLast(':').toInt()
        val q = LinkedBlockingQueue<JSONObject>()
        val c = Client(h, p, "via-tunnel") { q.put(it) }
        var w: JSONObject? = null
        while (true) { w = q.poll(20, TimeUnit.SECONDS) ?: break; if (w.optString("t") == "welcome") break }
        assertEquals("via-tunnel", w?.optString("nick"))
        val ext = System.getenv("WAIT_EXTERNAL_S")?.toLong() ?: 0L  // laisse le temps à un client Python de tester
        if (ext > 0) Thread.sleep(ext * 1000)
        c.close(); t.close(); relay.close()
    }
}
