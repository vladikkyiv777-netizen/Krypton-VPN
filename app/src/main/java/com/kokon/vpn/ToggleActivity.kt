package com.kokon.vpn

import android.app.Activity
import android.content.Intent
import android.net.VpnService
import android.os.Bundle

/** Кнопка виджета. Не экспортируется: другие приложения не могут управлять VPN. */
class ToggleActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val tunnel = Intent(this, VpnTunnel::class.java)
        val ids = Servers.lastIds(this)
        when {
            VpnTunnel.state != "off" -> startService(tunnel.setAction(VpnTunnel.STOP))
            ids.isNotEmpty() && VpnService.prepare(this) == null ->
                startForegroundService(tunnel.putExtra(VpnTunnel.IDS, ids.toTypedArray()))
            else -> startActivity(Intent(this, MainActivity::class.java))
        }
        finish()
    }
}
