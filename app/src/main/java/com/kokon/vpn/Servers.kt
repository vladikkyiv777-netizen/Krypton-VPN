package com.kokon.vpn

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class Server(
    val id: String, val country: String, val name: String, val link: String, val plus: Boolean,
    val p2p: Boolean = false, val tor: Boolean = false,
)

/** Список из админки. Последний удачный ответ хранится на телефоне на случай блокировки API. */
object Servers {
    private fun prefs(c: Context) = c.getSharedPreferences("servers", Context.MODE_PRIVATE)

    fun all(c: Context): List<Server> =
        parse(prefs(c).getString("own", "[]")!!) + parse(prefs(c).getString("json", "[]")!!)

    /** Свой сервер по ссылке vless://, без админки. */
    fun add(c: Context, link: String, fallbackName: String): Boolean {
        try { XrayConfig.build(link) } catch (e: Exception) { return false }
        val id = "own-" + Integer.toHexString(link.hashCode())
        val rows = JSONArray(prefs(c).getString("own", "[]"))
        if (parse(rows.toString()).none { it.id == id }) {
            val name = Uri.parse(link).fragment?.takeIf { it.isNotBlank() } ?: fallbackName
            rows.put(JSONObject().put("id", id).put("country", "").put("name", name).put("link", link).put("plus", false))
            prefs(c).edit().putString("own", rows.toString()).apply()
        }
        return true
    }

    private fun parse(text: String): List<Server> = JSONArray(text).let { a ->
        (0 until a.length()).map { i ->
            val o = a.getJSONObject(i)
            Server(o.getString("id"), o.getString("country"), o.getString("name"), o.getString("link"), o.getBoolean("plus"),
                o.optBoolean("p2p"), o.optBoolean("tor"))
        }
    }

    /** Вызывать не из главного потока. */
    fun refresh(c: Context): Boolean {
        for (address in Account.apiUrls(c)) {
            try {
                val url = URL(address.trim())
                require(url.protocol == "https")
                val http = url.openConnection() as HttpURLConnection
                http.connectTimeout = 8000
                http.readTimeout = 8000
                http.instanceFollowRedirects = false
                Account.token(c)?.let { http.setRequestProperty("Authorization", "Bearer $it") }
                val text = http.inputStream.bufferedReader().use { it.readText() }
                parse(text)
                prefs(c).edit().putString("json", text).apply()
                return true
            } catch (e: Exception) { continue }
        }
        return false
    }

    /** Для интерфейса: без ссылок и ключей. */
    fun publicJson(c: Context): String = JSONArray().also { out ->
        all(c).forEach { out.put(JSONObject().put("id", it.id).put("country", it.country).put("name", it.name).put("plus", it.plus)
            .put("p2p", it.p2p).put("tor", it.tor)) }
    }.toString()

    /** Личные ключи не должны оставаться после выхода из аккаунта. */
    fun forget(c: Context) = prefs(c).edit().remove("json").apply()

    fun remove(c: Context, id: String) {
        val rows = JSONArray(prefs(c).getString("own", "[]"))
        val kept = JSONArray()
        for (i in 0 until rows.length()) if (rows.getJSONObject(i).getString("id") != id) kept.put(rows.getJSONObject(i))
        prefs(c).edit().putString("own", kept.toString()).apply()
    }

    fun byIds(c: Context, ids: List<String>): List<Server> {
        val map = all(c).associateBy { it.id }
        return ids.mapNotNull { map[it] }
    }

    fun saveIds(c: Context, ids: List<String>) = prefs(c).edit().putString("last", ids.joinToString(",")).apply()
    fun lastIds(c: Context): List<String> = prefs(c).getString("last", "")!!.split(",").filter { it.isNotEmpty() }
}
