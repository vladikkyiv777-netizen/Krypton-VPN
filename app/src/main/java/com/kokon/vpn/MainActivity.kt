package com.kokon.vpn

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.pm.PackageManager
import android.content.Intent
import android.net.VpnService
import android.provider.Settings
import android.net.Uri
import android.os.Bundle
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import org.json.JSONObject

class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var billing: Billing
    private var last: Billing.State? = null
    private var loaded = false
    private var pending: List<String> = emptyList()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        web.fitsSystemWindows = true
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.addJavascriptInterface(Bridge(), "Native")
        web.webChromeClient = WebChromeClient() // нужен для окна ввода ссылки
        web.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView, url: String) { loaded = true; send(); sendAccount(); sendServers(); sendVpn(); reload(); syncAccount() }
            // Никаких внешних страниц: мост доступен только нашему локальному экрану.
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
        }
        billing = Billing(this) { last = it; send(); claim() }
        setContentView(web)
        web.loadUrl("file:///android_asset/index.html")
        billing.start()
        VpnTunnel.listener = { runOnUiThread { sendVpn() } }
        if (android.os.Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf("android.permission.POST_NOTIFICATIONS"), 2)
    }

    private fun send() {
        val s = last ?: return
        if (!loaded) return
        val json = JSONObject().put("plus", s.plus).put("price", s.price)
            .put("trial", s.trial).put("canBuy", s.canBuy)
        web.evaluateJavascript("window.onBilling($json)", null)
    }

    private fun js(code: String) { if (loaded) web.evaluateJavascript(code, null) }
    private fun sendServers() = js("window.onServers(${Servers.publicJson(this)})")
    private fun sendVpn() = js("window.onVpn('${VpnTunnel.state}',${JSONObject.quote(VpnTunnel.serverId)},${VpnTunnel.lastFailed})")
    private fun reload() = Thread { Servers.refresh(applicationContext); runOnUiThread { if (!isDestroyed) sendServers() } }.start()

    private var claimed = ""

    /** Передаёт покупку серверу: один раз для пары «аккаунт + покупка», при ошибке повторит позже. */
    private fun claim() {
        val purchase = last?.token.orEmpty()
        val account = Account.token(this) ?: return
        if (purchase.isEmpty() || claimed == account + purchase) return
        claimed = account + purchase
        Thread {
            val error = Account.purchase(applicationContext, purchase)
            runOnUiThread {
                if (error != "") claimed = ""
                if (isDestroyed) return@runOnUiThread
                if (!error.isNullOrEmpty()) toast(error)
                if (error == "") { sendAccount(); reload() }
            }
        }.start()
    }

    private fun sendAccount() = js("window.onAccount(${Account.json(this)})")
    private fun syncAccount() = Thread { Account.sync(applicationContext); runOnUiThread { if (!isDestroyed) sendAccount() } }.start()
    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    private fun startTunnel() =
        startForegroundService(Intent(this, VpnTunnel::class.java).putExtra(VpnTunnel.IDS, pending.toTypedArray()))

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == 1) { if (resultCode == RESULT_OK) startTunnel() else sendVpn() }
    }

    override fun onResume() { super.onResume(); billing.refresh() }
    override fun onDestroy() { VpnTunnel.listener = null; billing.close(); web.destroy(); super.onDestroy() }

    private fun chooseApps() {
        val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = packageManager.queryIntentActivities(launcher, 0)
            .map { it.activityInfo.packageName to it.loadLabel(packageManager).toString() }
            .filter { it.first != packageName }.distinctBy { it.first }.sortedBy { it.second.lowercase() }
        val selected = Options.apps(this).toMutableSet()
        AlertDialog.Builder(this)
            .setMultiChoiceItems(
                apps.map { it.second }.toTypedArray(),
                BooleanArray(apps.size) { apps[it].first in selected },
            ) { _, i, on -> if (on) selected.add(apps[i].first) else selected.remove(apps[i].first) }
            .setPositiveButton(android.R.string.ok) { _, _ -> Options.saveApps(this, selected) }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    inner class Bridge {
        /** id пустой: перебрать все доступные серверы. */
        @JavascriptInterface fun connect(id: String) = runOnUiThread {
            val plus = last?.plus == true || Account.plus(this@MainActivity)
            // Пока покупки закрыты (VPN_READY=false), Plus-серверы доступны только в отладочной сборке.
            val usable = Servers.all(this@MainActivity).filter { plus || !it.plus || BuildConfig.DEBUG }
            val first = usable.filter { it.id == id }
            pending = (first + usable.filter { it.id != id }).map { it.id }
            if (pending.isEmpty()) return@runOnUiThread
            Servers.saveIds(this@MainActivity, pending)
            val ask = VpnService.prepare(this@MainActivity)
            if (ask != null) startActivityForResult(ask, 1) else startTunnel()
        }
        @JavascriptInterface fun add(link: String) = runOnUiThread {
            if (Servers.add(this@MainActivity, link.trim(), "Мой сервер")) sendServers()
            else Toast.makeText(this@MainActivity, "Неверная ссылка vless://", Toast.LENGTH_LONG).show()
        }
        @JavascriptInterface fun options(json: String) = Options.save(applicationContext, json)
        @JavascriptInterface fun pickApps() = runOnUiThread { chooseApps() }
        @JavascriptInterface fun remove(id: String) = runOnUiThread { Servers.remove(this@MainActivity, id); sendServers() }
        @JavascriptInterface fun logs() = runOnUiThread {
            val text = synchronized(VpnTunnel.journal) { VpnTunnel.journal.joinToString("\n") }
            AlertDialog.Builder(this@MainActivity).setMessage(text.ifEmpty { "—" })
                .setPositiveButton(android.R.string.ok, null).show()
        }
        @JavascriptInterface fun notifications() = runOnUiThread {
            startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        }
        @JavascriptInterface fun account(action: String, email: String, password: String) {
            if (action != "login" && action != "register") return
            Thread {
                val error = Account.sign(applicationContext, action, email, password)
                runOnUiThread { if (error.isNotEmpty()) toast(error); if (!isDestroyed) { sendAccount(); if (error.isEmpty()) { reload(); claim() } } }
            }.start()
        }
        @JavascriptInterface fun logout() = runOnUiThread { Account.logout(this@MainActivity); Servers.forget(this@MainActivity); sendAccount(); sendServers(); reload() }
        @JavascriptInterface fun panel(address: String) = runOnUiThread {
            if (Account.setPanel(this@MainActivity, address)) { sendAccount(); reload() }
            else toast("Адрес должен начинаться с https://")
        }
        @JavascriptInterface fun icon(light: Boolean) = runOnUiThread {
            fun set(name: String, on: Boolean) = packageManager.setComponentEnabledSetting(
                ComponentName(this@MainActivity, "com.kokon.vpn.$name"),
                if (on) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                PackageManager.DONT_KILL_APP)
            // Сначала включаем новый значок, чтобы приложение не пропало из списка.
            set(if (light) "IconLight" else "IconDark", true)
            set(if (light) "IconDark" else "IconLight", false)
        }
        @JavascriptInterface fun widget() = runOnUiThread {
            val manager = getSystemService(AppWidgetManager::class.java)
            if (manager.isRequestPinAppWidgetSupported)
                manager.requestPinAppWidget(ComponentName(this@MainActivity, Widget::class.java), null, null)
            else toast("Добавьте виджет через главный экран")
        }
        @JavascriptInterface fun report() = runOnUiThread {
            val log = synchronized(VpnTunnel.journal) { VpnTunnel.journal.joinToString("\n") }
            val send = Intent(Intent.ACTION_SEND).setType("text/plain")
                .putExtra(Intent.EXTRA_SUBJECT, "Krypton: проблема")
                .putExtra(Intent.EXTRA_TEXT, "Android ${android.os.Build.VERSION.RELEASE}\n$log\n\nОпишите проблему:")
            startActivity(Intent.createChooser(send, null))
        }
        @JavascriptInterface fun disconnect() = runOnUiThread {
            startService(Intent(this@MainActivity, VpnTunnel::class.java).setAction(VpnTunnel.STOP))
        }
        @JavascriptInterface fun vpnSettings() = runOnUiThread { startActivity(Intent(Settings.ACTION_VPN_SETTINGS)) }
        @JavascriptInterface fun refresh() = runOnUiThread { reload() }
        @JavascriptInterface fun buy() = runOnUiThread { billing.buy() }
        @JavascriptInterface fun manage() = runOnUiThread {
            val url = "https://play.google.com/store/account/subscriptions?sku=${Billing.PRODUCT_ID}&package=$packageName"
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        }
    }
}
