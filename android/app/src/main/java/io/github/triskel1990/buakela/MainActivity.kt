package io.github.triskel1990.buakela

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject

private const val BG = 0xFF0D0E12.toInt()
private const val PANEL = 0xFF15161D.toInt()
private const val CARD = 0xFF1C1E27.toInt()
private const val ACCENT = 0xFF7B6CFF.toInt()
private const val BUBBLE = 0xFF2B2545.toInt()
private const val TEXT = 0xFFF2F3F7.toInt()
private const val MUTED = 0xFF9AA0AE.toInt()
private const val OK = 0xFF2FBF71.toInt()
private const val ERR = 0xFFD9534F.toInt()
private const val BADGE = 0xFFE5484D.toInt()
private val PALETTE = intArrayOf(0xFF7B6CFF.toInt(), 0xFF5B8CFF.toInt(), 0xFF2FBF71.toInt(), 0xFFE0A030.toInt(),
    0xFFD9534F.toInt(), 0xFF2F9BC9.toInt(), 0xFFC86BFA.toInt())
private const val PICK_FILE = 1
private const val PICK_PHOTO = 2
private const val PICK_SHARE = 3

/** Rond : photo, ou couleur + initiale (mêmes couleurs que la version PC). */
class AvatarView(ctx: Context, private val sizeDp: Int) : View(ctx) {
    var nick = ""
    var photo: Bitmap? = null
    var online = false
    private val p = Paint(Paint.ANTI_ALIAS_FLAG)

    override fun onMeasure(w: Int, h: Int) {
        val s = (sizeDp * resources.displayMetrics.density).toInt()
        setMeasuredDimension(s, s)
    }

    override fun onDraw(c: Canvas) {
        val s = width.toFloat()
        val bmp = photo
        p.shader = null
        if (bmp != null) {
            p.shader = BitmapShader(bmp, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP).apply {
                setLocalMatrix(Matrix().apply { setScale(s / bmp.width, s / bmp.height) })
            }
            c.drawCircle(s / 2, s / 2, s / 2, p)
            p.shader = null
        } else {
            p.color = PALETTE[nick.sumOf { it.code } % PALETTE.size]
            c.drawCircle(s / 2, s / 2, s / 2, p)
            p.color = Color.WHITE
            p.textSize = s * 0.42f
            p.typeface = Typeface.DEFAULT_BOLD
            p.textAlign = Paint.Align.CENTER
            c.drawText((nick.take(1).ifEmpty { "?" }).uppercase(), s / 2, s / 2 - (p.descent() + p.ascent()) / 2, p)
        }
        if (online) {
            val r = s * 0.15f
            p.color = PANEL
            c.drawCircle(s - r, s - r, r + 2, p)
            p.color = OK
            c.drawCircle(s - r, s - r, r, p)
        }
    }
}

class MainActivity : Activity() {
    private var chatWith: String? = null
    private lateinit var root: FrameLayout
    private val dp get() = resources.displayMetrics.density
    private fun px(v: Int) = (v * dp).toInt()

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        window.statusBarColor = BG
        window.navigationBarColor = BG
        root = FrameLayout(this).apply { setBackgroundColor(BG) }
        setContentView(root)
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 0)
        Hub.app = applicationContext
        if (Hub.nick.isBlank()) showSetup() else startConnection()
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    private fun handleIntent(i: Intent?) {
        val who = i?.getStringExtra("chat") ?: return
        if (Hub.nick.isNotBlank()) openChat(who)
    }

    private fun startConnection() {
        startForegroundService(Intent(this, BuakelaService::class.java))
        Hub.start(this)
        askBatteryOnce()
        render()
    }

    /** Sans cette exception, Android coupe le réseau de l'appli en veille : on disparaît de « En ligne ». */
    @android.annotation.SuppressLint("BatteryLife")
    private fun askBatteryOnce() {
        val prefs = getSharedPreferences("cfg", MODE_PRIVATE)
        val pm = getSystemService(android.os.PowerManager::class.java)
        if (pm.isIgnoringBatteryOptimizations(packageName) || prefs.getBoolean("askedBattery", false)) return
        prefs.edit().putBoolean("askedBattery", true).apply()
        askBattery()
    }

    @android.annotation.SuppressLint("BatteryLife")
    private fun askBattery() {
        runCatching {
            startActivity(Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, android.net.Uri.parse("package:$packageName")))
        }
    }

    override fun onResume() {
        super.onResume()
        Hub.ui = { render() }
        Hub.askOffer = { askOffer(it) }
        Hub.visibleChat = chatWith
        chatWith?.let { Hub.markSeen(it) }
        Hub.checkUpdateSoon()
        Hub.offers.values.toList().forEach { askOffer(it) } // propositions arrivées pendant que l'app était cachée
        render()
    }

    override fun onPause() {
        super.onPause()
        Hub.ui = null
        Hub.askOffer = null
        Hub.visibleChat = null
    }

    @Deprecated("API Activity")
    override fun onBackPressed() {
        if (chatWith != null) {
            chatWith = null
            Hub.visibleChat = null
            render()
        } else moveTaskToBack(true) // reste connecté en arrière-plan
    }

    // ---------------------------------------------------------------- écrans
    private fun render() {
        if (Hub.nick.isBlank()) return
        val who = chatWith
        root.removeAllViews()
        root.addView(if (who == null) peopleScreen() else chatScreen(who))
    }

    private fun text(s: String, size: Float = 15f, color: Int = TEXT, bold: Boolean = false) = TextView(this).apply {
        text = s; textSize = size; setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    private fun rounded(color: Int, radiusDp: Int) = GradientDrawable().apply { setColor(color); cornerRadius = radiusDp * dp }

    private fun button(s: String, accent: Boolean, onClick: () -> Unit) = Button(this).apply {
        text = s; isAllCaps = false; setTextColor(Color.WHITE); textSize = 14f
        background = rounded(if (accent) ACCENT else CARD, 10)
        setPadding(px(14), px(8), px(14), px(8))
        setOnClickListener { onClick() }
    }

    private fun header(): View = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL
        setPadding(px(16), px(14), px(16), px(12))
        addView(ImageView(context).apply { setImageResource(R.mipmap.ic_launcher) }, LinearLayout.LayoutParams(px(34), px(34)))
        addView(text("  BUAKELA ", 19f, TEXT, true))
        addView(text("NGAI", 19f, ACCENT, true), LinearLayout.LayoutParams(0, -2, 1f))
        addView(text("⟳", 24f, ACCENT, true).apply {  // Actualiser : nouvelle connexion, nouvelle liste
            setPadding(px(8), 0, px(14), 0)
            setOnClickListener { Hub.status = "Actualisation…"; Hub.reconnect(); render() }
        })
        addView(AvatarView(context, 36).apply {
            nick = Hub.myNick.ifEmpty { Hub.nick }; photo = Hub.photos[Hub.nick]
            setOnClickListener { showSetup() }
        })
    }

    private fun peopleScreen(): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(header())
        col.addView(text("● " + Hub.status, 13f, if (Hub.client != null) OK else ERR).apply { setPadding(px(16), 0, px(16), px(8)) })
        Hub.updateUrl?.let { url ->
            col.addView(text("Nouvelle version ${Hub.updateTag} — toucher pour l'installer", 14f, Color.WHITE, true).apply {
                background = rounded(ACCENT, 10); setPadding(px(14), px(10), px(14), px(10))
                setOnClickListener { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
            }, LinearLayout.LayoutParams(-1, -2).apply { setMargins(px(12), 0, px(12), px(8)) })
        }
        if (!getSystemService(android.os.PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)) {
            // sans cette exception Android coupe le réseau en veille : on disparaît d'« En ligne »
            col.addView(text("⚠ Pour rester en ligne écran éteint : toucher ici puis « Autoriser »", 14f, Color.WHITE, true).apply {
                background = rounded(ERR, 10); setPadding(px(14), px(10), px(14), px(10))
                setOnClickListener { askBattery() }
            }, LinearLayout.LayoutParams(-1, -2).apply { setMargins(px(12), 0, px(12), px(8)) })
        }
        col.addView(text("EN LIGNE", 12f, MUTED, true).apply { setPadding(px(16), px(6), px(16), px(6)) })
        // Recherche par surnom : le même champ est gardé d'un rafraîchissement à l'autre (texte + clavier).
        val box = searchBox ?: EditText(this).apply {
            hint = "🔍 Rechercher un surnom"; setHintTextColor(MUTED); setTextColor(TEXT); textSize = 14f
            background = rounded(CARD, 10); setPadding(px(12), px(8), px(12), px(8)); isSingleLine = true
            addTextChangedListener(object : android.text.TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun afterTextChanged(s: android.text.Editable?) { fillPeople() }
            })
        }.also { searchBox = it }
        val hadFocus = box.hasFocus()
        (box.parent as? ViewGroup)?.removeView(box)
        col.addView(box, LinearLayout.LayoutParams(-1, -2).apply { setMargins(px(12), 0, px(12), px(6)) })
        if (hadFocus) box.requestFocus()
        val view = if (Hub.friends.isEmpty()) "all" else Hub.view
        col.addView(LinearLayout(this).apply {
            setPadding(px(12), 0, px(12), px(6))
            for ((key, label) in listOf("friends" to "★ Amis", "all" to "Tout le monde")) {
                addView(text(label, 14f, if (key == view) Color.WHITE else MUTED, true).apply {
                    gravity = Gravity.CENTER; setPadding(0, px(8), 0, px(8))
                    background = rounded(if (key == view) ACCENT else CARD, 10)
                    setOnClickListener { Hub.view = key; render() }
                }, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(if (key == "all") px(6) else 0, 0, 0, 0) })
            }
        })
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        peopleBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.addView(peopleBox)
        fillPeople()
        val transfers = Hub.transfers.entries.toList().asReversed()
        if (transfers.isNotEmpty()) {
            list.addView(LinearLayout(this).apply {
                setPadding(px(16), px(18), px(16), px(6))
                addView(text("TRANSFERTS", 12f, MUTED, true), LinearLayout.LayoutParams(0, -2, 1f))
                addView(text("🗑 Vider", 13f, ACCENT, true).apply { setOnClickListener { Hub.clearTransfers() } })
            })
            for ((k, t) in transfers) list.addView(transferCard(k, t))
        }
        col.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        col.addView(LinearLayout(this).apply {
            setPadding(px(12), px(6), px(12), 0)
            addView(button("📁 Mes fichiers partagés", false) { showMyShares() }, LinearLayout.LayoutParams(0, -2, 1f))
            addView(button("🗄 Archives", false) { showArchives() }, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(px(8), 0, 0, 0) })
        })
        col.addView(text("Créé par The King 3 · 2026", 11f, MUTED).apply { gravity = Gravity.CENTER; setPadding(0, px(8), 0, px(10)) },
            LinearLayout.LayoutParams(-1, -2))
        return col
    }

    private var searchBox: EditText? = null
    private var peopleBox: LinearLayout? = null

    private fun fillPeople() {
        val box = peopleBox ?: return
        box.removeAllViews()
        val q = searchBox?.text?.toString().orEmpty()
        val names = Hub.visibleUsers(q)
        val msg = when {
            names.isNotEmpty() -> if (Hub.friends.isEmpty()) "Astuce : touchez ☆ pour ajouter un ami." else null
            q.isNotBlank() -> "Aucun surnom ne correspond."
            Hub.users.isEmpty() -> "Personne d'autre en ligne pour l'instant."
            else -> "Aucun ami en ligne. Passez sur « Tout le monde » et touchez ☆ pour ajouter un ami."
        }
        msg?.let { box.addView(text(it, 13f, MUTED).apply { setPadding(px(16), px(6), px(16), px(6)) }) }
        for (n in names) box.addView(personRow(n))
    }

    private fun personRow(n: String): View = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL
        setPadding(px(16), px(10), px(16), px(10))
        val on = n in Hub.users
        addView(AvatarView(context, 46).apply { nick = n; photo = Hub.photos[n]; online = on })
        val u = Hub.unread[n] ?: 0
        addView(text("  $n" + if (on) "" else "  (hors ligne)", 16f, if (on) TEXT else MUTED, u > 0), LinearLayout.LayoutParams(0, -2, 1f))
        if (u > 0) addView(text(if (u < 10) "$u" else "9+", 12f, Color.WHITE, true).apply {
            gravity = Gravity.CENTER; background = rounded(BADGE, 12); minWidth = px(24); setPadding(px(7), px(2), px(7), px(2))
        })
        val fr = n in Hub.friends
        addView(text(if (fr) "★" else "☆", 24f, if (fr) ACCENT else MUTED).apply {
            setPadding(px(14), 0, 0, 0)
            setOnClickListener { Hub.toggleFriend(n); render() }
        })
        setOnClickListener { openChat(n) }
    }

    private fun transferCard(key: String, t: Transfer): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(CARD, 10)
        setPadding(px(12), px(10), px(12), px(10))
        addView(LinearLayout(context).apply {
            addView(text(t.title, 13f, TEXT, true), LinearLayout.LayoutParams(0, -2, 1f))
            if (Hub.isJob(key)) addView(text("✕", 18f, MUTED, true).apply {  // annuler cet envoi
                setPadding(px(12), 0, 0, 0)
                setOnClickListener { Hub.cancelJob(key) }
            })
        })
        val pct = if (t.total > 0) (100 * t.done / t.total).toInt() else 0
        addView(ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100; progress = if (t.state == "done") 100 else pct
            progressTintList = android.content.res.ColorStateList.valueOf(ACCENT)
        })
        val (label, color) = when (t.state) {
            "run" -> "$pct % — ${human(t.done)} / ${human(t.total)}" + (if (t.info.isNotEmpty()) " — ${t.info}" else "") + speedText(t) to MUTED
            "done" -> "terminé ✔ " + t.info to OK
            "fail" -> "échec : " + t.info to ERR
            else -> t.info to MUTED
        }
        addView(text(label, 12f, color))
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { setMargins(px(12), 0, px(12), px(8)) }
    }

    /** Vitesse et temps restant : rapide si la connexion l'est, lent sinon. */
    private fun speedText(t: Transfer): String {
        if (t.speed <= 0) return " — via le serveur"
        val left = ((t.total - t.done) / t.speed).toLong()
        val eta = when {
            left < 60 -> "$left s"
            left < 3600 -> "${left / 60} min"
            else -> "${left / 3600} h ${left % 3600 / 60} min"
        }
        return " — ${human(t.speed.toLong())}/s, reste $eta"
    }

    private fun openChat(n: String) {
        chatWith = n
        Hub.visibleChat = n
        Hub.unread[n] = 0
        Hub.markSeen(n)
        render()
    }

    private fun chatScreen(n: String): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(10), px(12), px(16), px(12))
            setBackgroundColor(PANEL)
            addView(text("‹", 30f, TEXT).apply { setPadding(px(6), 0, px(12), 0); setOnClickListener { onBackPressed() } })
            addView(AvatarView(context, 40).apply { nick = n; photo = Hub.photos[n]; online = n in Hub.users; setOnClickListener { showProfile(n) } })
            addView(text("  $n" + if (n in Hub.users) "" else "  (hors ligne)", 17f, TEXT, true).apply { setOnClickListener { showProfile(n) } },
                LinearLayout.LayoutParams(0, -2, 1f))
            addView(text("📁", 22f, ACCENT).apply { setPadding(px(10), 0, px(10), 0); setOnClickListener { showProfile(n) } })
            addView(text("🗑", 22f, MUTED).apply { setPadding(px(10), 0, 0, 0); setOnClickListener { confirmArchive(n) } })
        })
        val msgs = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(px(10), px(10), px(10), px(10)) }
        val list = Hub.chats[n].orEmpty()
        if (list.isEmpty()) msgs.addView(text("Écrivez votre premier message à $n.", 14f, MUTED).apply { gravity = Gravity.CENTER },
            LinearLayout.LayoutParams(-1, -2))
        for (m in list) msgs.addView(bubble(m))
        val scroll = ScrollView(this).apply { addView(msgs) }
        col.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
        val input = EditText(this).apply {
            hint = "Message"; setHintTextColor(MUTED); setTextColor(TEXT); background = rounded(CARD, 20)
            setPadding(px(14), px(10), px(14), px(10))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            imeOptions = EditorInfo.IME_ACTION_SEND
        }
        val send = {
            val s = input.text.toString().trim()
            if (s.isNotEmpty() && n in Hub.users && Hub.sendChat(n, s)) input.setText("")
        }
        input.setOnEditorActionListener { _, _, _ -> send(); true }
        col.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(8), px(8), px(8), px(10))
            addView(button("📎", false) {
                if (n in Hub.users) startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), PICK_FILE)
            })
            addView(input, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(px(8), 0, px(8), 0) })
            addView(button("Envoyer", true) { send() })
        })
        return col
    }

    private fun bubble(m: Msg): View {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        if (m.mine == null) {
            box.addView(text(m.text, 12f, MUTED).apply { gravity = Gravity.CENTER; setTypeface(typeface, Typeface.ITALIC) },
                LinearLayout.LayoutParams(-1, -2))
        } else {
            box.gravity = if (m.mine) Gravity.END else Gravity.START
            box.addView(text(m.text, 15f, if (m.mine) Color.WHITE else TEXT).apply {
                background = rounded(if (m.mine) ACCENT else BUBBLE, 16)
                setPadding(px(12), px(8), px(12), px(8))
                maxWidth = (resources.displayMetrics.widthPixels * 0.75).toInt()
                setTextIsSelectable(true)
            })
            val mark = if (m.mine) (if (m.seen) "  ✓✓ Vu" else "  ✓") else ""
            box.addView(text(m.time + mark, 10f, if (m.seen) ACCENT else MUTED))
        }
        box.layoutParams = LinearLayout.LayoutParams(-1, -2).apply { setMargins(0, px(4), 0, px(4)) }
        return box
    }

    private fun showSetup() {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(px(24), px(40), px(24), px(24)) }
        col.addView(text("BUAKELA NGAI", 26f, ACCENT, true))
        col.addView(text("Envoi de fichiers et messagerie", 14f, MUTED).apply { setPadding(0, 0, 0, px(24)) })
        col.addView(text("Votre pseudo", 14f))
        val nickIn = EditText(this).apply {
            setText(Hub.nick); setTextColor(TEXT); background = rounded(CARD, 10); setPadding(px(12), px(10), px(12), px(10))
            inputType = InputType.TYPE_CLASS_TEXT
        }
        col.addView(nickIn, LinearLayout.LayoutParams(-1, -2).apply { setMargins(0, px(6), 0, px(20)) })
        col.addView(text("Photo de profil", 14f))
        val av = AvatarView(this, 80).apply { nick = Hub.nick.ifEmpty { "?" }; photo = Hub.photos[Hub.nick] }
        col.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, px(8), 0, px(24))
            addView(av)
            addView(button("Choisir une photo…", false) {
                startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*"), PICK_PHOTO)
            }, LinearLayout.LayoutParams(-2, -2).apply { setMargins(px(16), 0, px(8), 0) })
            addView(button("Retirer", false) { Hub.setMyPhoto(null); av.photo = null; av.invalidate() })
        })
        col.addView(button("Valider", true) {
            val n = nickIn.text.toString().trim().take(32)
            if (n.isEmpty()) return@button
            val first = Hub.nick.isBlank()
            Hub.saveNick(n)
            if (first) startConnection() else render()
        }, LinearLayout.LayoutParams(-1, -2))
        col.addView(text("Créé par The King 3", 11f, MUTED).apply { gravity = Gravity.CENTER; setPadding(0, px(20), 0, 0) },
            LinearLayout.LayoutParams(-1, -2))
        root.removeAllViews()
        root.addView(ScrollView(this).apply { addView(col) })
    }

    private fun info(title: String, msg: String) {
        if (!isFinishing) AlertDialog.Builder(this).setTitle(title).setMessage(msg).setPositiveButton("OK", null).show()
    }

    /** Profil : ses fichiers partagés, un toucher = téléchargement (sans qu'il ait à accepter). */
    private fun showProfile(n: String) {
        if (n !in Hub.users) { info(n, "$n n'est pas en ligne : ses fichiers partagés sont sur son appareil, éteint ou déconnecté."); return }
        val wait = AlertDialog.Builder(this).setTitle("Fichiers partagés de $n").setMessage("Recherche…").setNegativeButton("Fermer", null).show()
        Hub.requestShares(n) { list ->
            if (isFinishing) return@requestShares
            wait.dismiss()
            when {
                list == null -> info(n, "Pas de réponse de $n (appareil sans cette fonction, ou version trop ancienne).")
                list.length() == 0 -> info(n, "$n ne partage aucun fichier.")
                else -> {
                    val items = (0 until list.length()).map { list.getJSONObject(it) }
                    AlertDialog.Builder(this).setTitle("Fichiers partagés de $n — toucher pour télécharger")
                        .setItems(items.map { "${Hub.safeName(it)} — ${human(it.optLong("size"))}" }.toTypedArray()) { _, i -> download(n, items[i]) }
                        .setNegativeButton("Fermer", null).show()
                }
            }
        }
    }

    private fun download(n: String, it: JSONObject) {
        val name = Hub.safeName(it)
        val go = { if (!Hub.downloadShare(n, it.optString("sid"), name)) info(n, "$n n'est plus en ligne.") }
        if (Hub.isDangerous(name)) AlertDialog.Builder(this).setTitle(name)
            .setMessage("⚠ C'est une APPLICATION ou un PROGRAMME. Ne l'installez que si vous faites confiance à $n.\n\nTélécharger quand même ?")
            .setPositiveButton("Télécharger") { _, _ -> go() }.setNegativeButton("Annuler", null).show()
        else go()
    }

    private fun showMyShares() {
        val items = Hub.myShareList()
        val b = AlertDialog.Builder(this).setTitle("Mes fichiers partagés")
        if (items.isEmpty()) b.setMessage("Aucun fichier partagé.\n\nToute personne connectée qui ouvre votre profil pourra télécharger les fichiers ajoutés ici, sans vous demander. " +
            "Ils restent sur ce téléphone : téléphone éteint ou hors ligne = pas de téléchargement (il reprendra ensuite).")
        else b.setItems(items.map { it.second }.toTypedArray()) { _, i ->
            AlertDialog.Builder(this).setTitle(items[i].second)
                .setPositiveButton("Retirer du partage") { _, _ -> Hub.removeShare(items[i].first); showMyShares() }
                .setNegativeButton("Annuler", null).show()
        }
        b.setPositiveButton("Ajouter des fichiers") { _, _ ->
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true), PICK_SHARE)
        }
        b.setNegativeButton("Fermer", null).show()
    }

    private fun confirmArchive(n: String) {
        if (Hub.chats[n].orEmpty().none { it.mine != null }) { info(n, "Cette discussion est vide."); return }
        AlertDialog.Builder(this).setTitle("Retirer la discussion avec $n ?")
            .setMessage("Elle disparaît de la liste, mais une copie est gardée dans « Archives » (en bas de l'écran principal), " +
                "au cas où vous en auriez besoin plus tard (menaces, preuves). Vous pourrez l'y supprimer définitivement.")
            .setPositiveButton("Retirer") { _, _ -> Hub.archiveChat(n); chatWith = null; Hub.visibleChat = null; render() }
            .setNegativeButton("Annuler", null).show()
    }

    private fun showArchives() {
        val list = Hub.archives()
        if (list.isEmpty()) { info("Archives", "Aucune discussion archivée."); return }
        AlertDialog.Builder(this).setTitle("Archives (sur ce téléphone seulement)")
            .setItems(list.map { "${it[1]} — ${it[3]} messages — ${it[2]}" }.toTypedArray()) { _, i ->
                val a = list[i]
                AlertDialog.Builder(this).setTitle("${a[1]} (${a[2]})")
                    .setItems(arrayOf("Lire", "Restaurer", "Supprimer définitivement")) { _, w ->
                        when (w) {
                            0 -> info(a[1], Hub.archiveText(a[0]))
                            1 -> { Hub.restoreArchive(a[0]); render() }
                            else -> AlertDialog.Builder(this).setTitle("Supprimer définitivement ?")
                                .setMessage("La discussion avec ${a[1]} ne pourra plus être récupérée.")
                                .setPositiveButton("Supprimer") { _, _ -> Hub.deleteArchive(a[0]) }
                                .setNegativeButton("Annuler", null).show()
                        }
                    }.setNegativeButton("Fermer", null).show()
            }.setNegativeButton("Fermer", null).show()
    }

    private fun askOffer(m: JSONObject) {
        val id = m.optString("id")
        if (!Hub.offers.containsKey(id)) return
        AlertDialog.Builder(this)
            .setTitle("Fichier de ${m.optString("from")}")
            .setMessage("${m.optString("from")} veut vous envoyer :\n\n${Hub.safeName(m)} (${human(m.optLong("size"))})" +
                (if (Hub.isDangerous(Hub.safeName(m))) "\n\n⚠ C'est une APPLICATION ou un PROGRAMME. Ne l'installez que si vous connaissez et attendiez ce fichier." else "") +
                "\n\nAccepter ?")
            .setPositiveButton("Accepter") { _, _ -> Hub.answerOffer(m, true) }
            .setNegativeButton("Refuser") { _, _ -> Hub.answerOffer(m, false) }
            .setCancelable(false)
            .show()
    }

    @Deprecated("API Activity")
    override fun onActivityResult(req: Int, res: Int, data: Intent?) {
        super.onActivityResult(req, res, data)
        if (res != RESULT_OK || data == null) return
        if (req == PICK_SHARE) {
            val clip = data.clipData
            if (clip != null) for (i in 0 until clip.itemCount) Hub.addShare(clip.getItemAt(i).uri)
            else data.data?.let { Hub.addShare(it) }
            showMyShares()
            return
        }
        val uri = data.data ?: return
        when (req) {
            PICK_FILE -> chatWith?.let { Hub.sendFile(it, uri) }
            PICK_PHOTO -> { Hub.setMyPhoto(uri); showSetup() }
        }
    }
}
