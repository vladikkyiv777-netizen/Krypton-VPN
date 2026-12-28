package com.kokon.vpn

import android.content.Context
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/** Вход в аккаунт на вашем сервере. Пароль на телефоне не сохраняется. */
object Account {
    private fun prefs(c: Context) = c.getSharedPreferences("account", Context.MODE_PRIVATE)

    fun panel(c: Context): String = prefs(c).getString("panel", "")!!

    fun setPanel(c: Context, address: String): Boolean {
        val clean = address.trim().trimEnd('/').removeSuffix("/admin").removeSuffix("/api/servers")
        if (clean.isNotEmpty() && !clean.startsWith("https://")) return false
        prefs(c).edit().clear().putString("panel", clean).apply()
        return true
    }

    fun apiUrls(c: Context): List<String> =
        if (panel(c).isNotEmpty()) listOf(panel(c) + "/api/servers") else BuildConfig.API_URLS.split(",")

    private fun base(c: Context) = apiUrls(c).first().trim().removeSuffix("/servers")

    fun json(c: Context): String = JSONObject().put("email", prefs(c).getString("email", ""))
        .put("plus", prefs(c).getBoolean("plus", false)).put("panel", panel(c)).toString()

    private fun request(address: String, body: JSONObject?, token: String?): Pair<Int, JSONObject> {
        val url = URL(address)
        require(url.protocol == "https")
        val http = url.openConnection() as HttpURLConnection
        http.connectTimeout = 8000
        http.readTimeout = 8000
        http.instanceFollowRedirects = false
        if (token != null) http.setRequestProperty("Authorization", "Bearer $token")
        if (body != null) {
            http.doOutput = true
            http.setRequestProperty("Content-Type", "application/json")
            http.outputStream.use { it.write(body.toString().toByteArray()) }
        }
        val code = http.responseCode
        val stream = if (code < 400) http.inputStream else http.errorStream
        return code to JSONObject(stream.bufferedReader().use { it.readText() })
    }

    /** Не из главного потока. Возвращает текст ошибки или пустую строку. */
    fun sign(c: Context, action: String, email: String, password: String): String = try {
        val body = JSONObject().put("email", email).put("password", password)
        val (code, reply) = request("${base(c)}/$action", body, null)
        if (code == 200) {
            prefs(c).edit().putString("email", reply.getString("email")).putString("token", reply.getString("token"))
                .putBoolean("plus", reply.getBoolean("plus")).apply()
            ""
        } else reply.optString("error", "HTTP $code")
    } catch (e: Exception) {
        "Сервер аккаунтов недоступен. Проверьте адрес админки."
    }

    /** Обновляет Plus, выданный в админке. */
    /** Токен отправляется только на адрес админки. */
    fun token(c: Context): String? = prefs(c).getString("token", null)

    fun sync(c: Context) {
        val token = prefs(c).getString("token", null) ?: return
        try {
            val (code, reply) = request("${base(c)}/me", null, token)
            if (code == 200) prefs(c).edit().putBoolean("plus", reply.getBoolean("plus")).apply()
            else if (code == 401) logout(c)
        } catch (e: Exception) { }
    }

    /** Сервер проверяет покупку в Google и выдаёт Plus аккаунту. Не из главного потока. */
    fun purchase(c: Context, purchaseToken: String): String? {
        val token = token(c) ?: return null
        return try {
            val (code, reply) = request("${base(c)}/play", JSONObject().put("purchaseToken", purchaseToken), token)
            if (code == 200) {
                prefs(c).edit().putBoolean("plus", reply.getBoolean("plus")).apply()
                ""
            } else reply.optString("error", "HTTP $code")
        } catch (e: Exception) {
            null // нет связи: попробуем при следующем открытии
        }
    }

    fun plus(c: Context) = prefs(c).getBoolean("plus", false)
    fun logout(c: Context) = prefs(c).edit().remove("email").remove("token").remove("plus").apply()
}
