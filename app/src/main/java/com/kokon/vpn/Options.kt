package com.kokon.vpn

import android.content.Context
import android.net.IpPrefix
import android.net.VpnService
import android.os.Build
import java.net.InetAddress
import org.json.JSONObject

/** Настройки туннеля. Действуют при следующем подключении. */
object Options {
    private fun prefs(c: Context) = c.getSharedPreferences("options", Context.MODE_PRIVATE)

    fun save(c: Context, json: String) = prefs(c).edit().putString("json", json).apply()
    fun apps(c: Context): Set<String> = prefs(c).getStringSet("apps", emptySet())!!.toSet()
    fun saveApps(c: Context, apps: Set<String>) = prefs(c).edit().putStringSet("apps", apps).apply()

    private fun isIpv4(s: String) = s.split(".").let { p -> p.size == 4 && p.all { (it.toIntOrNull() ?: -1) in 0..255 } }

    /** id входного сервера Secure Core или пустая строка. */
    fun entry(c: Context): String = JSONObject(prefs(c).getString("json", "{}")!!).optString("entry")

    private fun json(c: Context) = JSONObject(prefs(c).getString("json", "{}")!!)
    fun protocol(c: Context): String = json(c).optString("protocol")
    fun fastOpen(c: Context) = json(c).optBoolean("tfo")
    fun fallback(c: Context) = json(c).optBoolean("fallback", true)

    fun apply(c: Context, builder: VpnService.Builder) {
        val o = JSONObject(prefs(c).getString("json", "{}")!!)
        val custom = o.optString("dns").trim()
        val dns = when {
            isIpv4(custom) -> listOf(custom)
            o.optBoolean("adblock") -> listOf("94.140.14.14", "94.140.15.15") // AdGuard DNS
            else -> listOf("1.1.1.1", "8.8.8.8")
        }
        dns.forEach { builder.addDnsServer(it) }
        // Без адреса IPv6 Android не выпускает IPv6-трафик мимо VPN.
        if (o.optBoolean("ipv6", true)) builder.addAddress("fd00:10:10::2", 128).addRoute("::", 0)

        if (o.optBoolean("lan") && Build.VERSION.SDK_INT >= 33) {
            listOf("10.0.0.0" to 8, "172.16.0.0" to 12, "192.168.0.0" to 16).forEach { (address, bits) ->
                builder.excludeRoute(IpPrefix(InetAddress.getByName(address), bits))
            }
        }

        val installed = apps(c).filter { app ->
            app != c.packageName && runCatching { c.packageManager.getPackageInfo(app, 0) }.isSuccess
        }
        // Само приложение всегда вне туннеля, иначе ядро зациклится на себе.
        if (o.optString("split") == "only" && installed.isNotEmpty()) {
            installed.forEach { builder.addAllowedApplication(it) }
        } else {
            builder.addDisallowedApplication(c.packageName)
            if (o.optString("split") == "except") installed.forEach { builder.addDisallowedApplication(it) }
        }
    }
}
