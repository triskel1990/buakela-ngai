package io.github.triskel1990.buakela

import com.jcraft.jsch.ChannelShell
import com.jcraft.jsch.JSch
import com.jcraft.jsch.KeyPair
import com.jcraft.jsch.Session
import java.io.File
import java.io.IOException

/** Tunnel SSH gratuit (pinggy, comme sur PC) : rend le relais de cet appareil joignable depuis internet. */
class Tunnel(private val localPort: Int, private val keyFile: File) {
    private var session: Session? = null

    /** Ouvre le tunnel et renvoie l'adresse publique « hôte:port ». */
    fun open(timeoutMs: Long = 30_000): String {
        val jsch = JSch()
        if (!keyFile.exists()) {  // le tunnel gratuit exige une clé SSH (n'importe laquelle)
            val kp = KeyPair.genKeyPair(jsch, KeyPair.RSA, 3072)
            kp.writePrivateKey(keyFile.path)
            kp.dispose()
        }
        jsch.addIdentity(keyFile.path)
        val s = jsch.getSession("tcp", "a.pinggy.io", 443)
        s.setConfig("StrictHostKeyChecking", "no")
        s.setServerAliveInterval(30_000)
        s.connect(20_000)
        session = s
        try {
            s.setPortForwardingR(0, "127.0.0.1", localPort)
            val ch = s.openChannel("shell") as ChannelShell
            ch.setPty(false)
            val inp = ch.inputStream
            ch.connect(10_000)
            val re = Regex("tcp://([\\w.-]+:\\d+)")  // pinggy affiche l'adresse publique
            val text = StringBuilder()
            val buf = ByteArray(4096)
            val end = System.currentTimeMillis() + timeoutMs
            while (System.currentTimeMillis() < end && s.isConnected) {
                if (inp.available() > 0) {
                    val n = inp.read(buf)
                    if (n < 0) break
                    text.append(String(buf, 0, n, Charsets.UTF_8))
                    re.find(text)?.let { return it.groupValues[1] }
                } else Thread.sleep(100)
            }
            throw IOException("le tunnel n'a pas donné d'adresse")
        } catch (e: Exception) {
            close()
            throw if (e is IOException) e else IOException(e.message ?: "tunnel impossible", e)
        }
    }

    val alive: Boolean get() = session?.isConnected == true

    fun close() {
        runCatching { session?.disconnect() }
        session = null
    }
}
