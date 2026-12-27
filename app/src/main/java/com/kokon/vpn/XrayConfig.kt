package com.kokon.vpn

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject

/** Превращает ссылку vless:// из админки в конфигурацию Xray. */
object XrayConfig {
    private fun obj(vararg p: Pair<String, Any>) = JSONObject().apply { p.forEach { put(it.first, it.second) } }
    private fun arr(vararg v: Any) = JSONArray().apply { v.forEach { put(it) } }

    /** entry: первый сервер цепочки (Secure Core), трафик идёт entry -> link. */
    fun build(link: String, entry: String? = null, fastOpen: Boolean = false): String {
        val exit = outbound(link, "proxy")
        val outbounds = arr(exit)
        if (entry != null) {
            exit.getJSONObject("streamSettings").put("sockopt", obj("dialerProxy" to "entry"))
            outbounds.put(outbound(entry, "entry"))
        }
        // TCP Fast Open касается только соединения, выходящего с телефона.
        val first = outbounds.getJSONObject(outbounds.length() - 1).getJSONObject("streamSettings")
        if (fastOpen) first.put("sockopt", obj("tcpFastOpen" to true))
        val tun = obj("tag" to "tun", "protocol" to "tun",
            "settings" to obj("name" to "xray0", "MTU" to 1500))
        return obj("log" to obj("loglevel" to "warning"), "inbounds" to arr(tun), "outbounds" to outbounds).toString()
    }

    private fun outbound(link: String, tag: String): JSONObject {
        val u = Uri.parse(link)
        require(u.scheme == "vless" && !u.userInfo.isNullOrEmpty() && u.host != null && u.port > 0) { "bad link" }
        fun q(k: String, d: String = "") = u.getQueryParameter(k) ?: d
        val network = q("type", "tcp")
        val security = q("security", "none")
        require(security == "reality" || security == "tls") { "only reality or tls" }

        val stream = obj("network" to network, "security" to security)
        if (security == "reality") stream.put("realitySettings", obj(
            "serverName" to q("sni"), "fingerprint" to q("fp", "chrome"),
            "publicKey" to q("pbk"), "shortId" to q("sid"), "spiderX" to q("spx", "/")))
        else stream.put("tlsSettings", obj("serverName" to q("sni", u.host!!), "fingerprint" to q("fp", "chrome")))
        when (network) {
            "ws" -> stream.put("wsSettings", obj("path" to q("path", "/"), "host" to q("host")))
            "grpc" -> stream.put("grpcSettings", obj("serviceName" to q("serviceName")))
            "xhttp" -> stream.put("xhttpSettings", obj("path" to q("path", "/"), "host" to q("host"), "mode" to q("mode", "auto")))
        }
        // Плоский формат: вложенный "vnext" новые версии Xray не принимают.
        return obj("tag" to tag, "protocol" to "vless",
            "settings" to obj("address" to u.host!!.trim('[', ']'), "port" to u.port,
                "id" to u.userInfo!!, "encryption" to q("encryption", "none"), "flow" to q("flow")),
            "streamSettings" to stream)
    }
}
