package com.kokon.vpn

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.VpnService
import android.os.Build
import android.os.ParcelFileDescriptor
import android.util.Log
import java.util.concurrent.Executors
import libv2ray.CoreCallbackHandler
import libv2ray.CoreController
import libv2ray.Libv2ray

class VpnTunnel : VpnService() {
    private val worker = Executors.newSingleThreadExecutor()
    private var tun: ParcelFileDescriptor? = null
    private var core: CoreController? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) { worker.execute { shutdown(); stopSelf() }; return START_NOT_STICKY }
        foreground()
        // После перезапуска системой (always-on) берём последний выбранный список.
        val ids = intent?.getStringArrayExtra(IDS)?.toList() ?: Servers.lastIds(this)
        worker.execute { connect(ids) }
        return START_STICKY
    }

    /** Пробует серверы по очереди, пока через один из них реально не пройдёт запрос. */
    private fun connect(ids: List<String>) {
        closeTunnel()
        publish("wait", "")
        Libv2ray.initCoreEnv(filesDir.absolutePath, "")
        val entryId = Options.entry(this)
        val entry = Servers.byIds(this, listOf(entryId)).firstOrNull()
        // Если Secure Core включён, без двойного маршрута не подключаемся.
        val usable = if (entryId.isEmpty()) Servers.byIds(this, ids)
            else if (entry == null) emptyList()
            else Servers.byIds(this, ids).filter { it.id != entry.id }
        val wanted = Options.protocol(this)
        val matching = usable.filter { wanted.isEmpty() || it.link.contains("security=$wanted") }
        val queue = if (Options.fallback(this)) matching else matching.take(1)
        note("Подключение, серверов: ${queue.size}")
        for (server in queue) {
            try {
                val config = XrayConfig.build(server.link, entry?.link, Options.fastOpen(this))
                val builder = Builder().setSession("Krypton VPN").setMtu(1500)
                    .addAddress("10.10.10.2", 32).addRoute("0.0.0.0", 0)
                Options.apply(this, builder)
                val descriptor = builder.establish() ?: throw IllegalStateException("no VPN permission")
                tun = descriptor
                val controller = Libv2ray.newCoreController(object : CoreCallbackHandler {
                    override fun startup(): Long = 0
                    override fun shutdown(): Long = 0
                    override fun onEmitStatus(code: Long, message: String?): Long = 0
                })
                core = controller
                controller.startLoop(config, descriptor.fd)
                controller.measureDelay("https://www.gstatic.com/generate_204")
                note("Подключено: ${server.name}")
                publish("on", server.id)
                return
            } catch (e: Exception) {
                note("Не отвечает: ${server.name} (${e.javaClass.simpleName})")
                closeTunnel()
            }
        }
        publish("off", "", true)
        stopSelf()
    }

    private fun closeTunnel() {
        try { core?.stopLoop() } catch (e: Exception) { Log.w("Kokon", "stop failed") }
        core = null
        tun?.close()
        tun = null
    }

    private fun shutdown() { closeTunnel(); note("Отключено"); publish("off", "") }

    private fun publish(state: String, id: String, failed: Boolean = false) {
        VpnTunnel.state = state; serverId = id
        lastFailed = failed
        listener?.invoke()
    }

    private fun foreground() {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("vpn", "VPN", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val note = Notification.Builder(this, "vpn").setSmallIcon(android.R.drawable.ic_lock_lock)
            .setContentTitle("Krypton VPN").setContentIntent(open).setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_SYSTEM_EXEMPTED)
        else startForeground(1, note)
    }

    override fun onRevoke() { worker.execute { shutdown(); stopSelf() } }
    override fun onDestroy() {
        // Не сбрасываем сообщение о неудачном подключении.
        worker.execute { closeTunnel(); if (state != "off") publish("off", "") }
        worker.shutdown()
        super.onDestroy()
    }

    companion object {
        /** Журнал без ссылок и ключей, только в памяти. */
        val journal = java.util.Collections.synchronizedList(mutableListOf<String>())
        fun note(line: String) {
            Log.i("Krypton", line)
            journal.add(java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.US).format(java.util.Date()) + "  " + line)
            while (journal.size > 100) journal.removeAt(0)
        }
        const val STOP = "stop"
        const val IDS = "ids"
        @Volatile var state = "off"
        @Volatile var serverId = ""
        @Volatile var lastFailed = false
        @Volatile var listener: (() -> Unit)? = null
    }
}
