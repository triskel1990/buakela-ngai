package io.github.triskel1990.buakela

import org.junit.Assume
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Vrai chemin d'un téléphone : annuaire -> tunnel internet -> serveur du PC. Manuel : LIVE=1 (+ LIVE_EXPECT=pseudo du PC). */
class LiveTest {
    @Test
    fun voitLePcParInternet() {
        Assume.assumeTrue(System.getenv("LIVE") == "1")
        val expect = System.getenv("LIVE_EXPECT") ?: ""
        val (host, port) = lookupAddress()
        println("adresse publiée : $host:$port")
        val seen = CountDownLatch(1)
        var users = ""
        val c = Client(host, port, "test-android") { m ->
            if (m.optString("t") == "users") {
                users = m.getJSONArray("list").toString()
                if (expect.isEmpty() || expect in users) seen.countDown()
            }
        }
        try {
            check(seen.await(60, TimeUnit.SECONDS)) { "pas vu « $expect » ; en ligne : $users" }
            println("en ligne : $users")
        } finally { c.close() }
    }
}
