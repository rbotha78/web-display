package io.github.rbotha78.webdisplay.manager

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import org.json.JSONArray
import org.json.JSONObject
import java.net.Inet4Address
import java.net.InetAddress

data class AllowedNetwork(
    val id: String,
    val label: String,
    val transport: String,
)

object NetworkMatcher {
    private const val ALLOWED_NETWORKS = "music_notification_networks"
    private const val MAX_ALLOWED = 12

    fun current(context: Context): AllowedNetwork? {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return null
        val network = cm.activeNetwork ?: return null
        return inspect(cm, network)
    }

    fun inspect(cm: ConnectivityManager, network: Network): AllowedNetwork? {
        val caps = cm.getNetworkCapabilities(network) ?: return null
        val transport = transportOf(
            hasVpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN),
            hasWifi = caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI),
            hasEthernet = caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET),
        ) ?: return null
        val props = cm.getLinkProperties(network) ?: return null
        return signatureFrom(transport, props)
    }

    fun transportOf(hasVpn: Boolean, hasWifi: Boolean, hasEthernet: Boolean): String? = when {
        hasVpn -> "vpn"
        hasWifi -> "wifi"
        hasEthernet -> "ethernet"
        else -> null
    }

    private fun signatureFrom(transport: String, props: LinkProperties): AllowedNetwork? {
        val ipv4Subnets = props.linkAddresses
            .mapNotNull { link ->
                val addr = link.address
                if (addr is Inet4Address && !addr.isLoopbackAddress) {
                    ipv4Cidr(addr.address, link.prefixLength)
                } else null
            }
            .distinct()
            .sorted()
        val gateways = props.routes
            .mapNotNull { route ->
                val gw = route.gateway
                if (gw is Inet4Address && !gw.isAnyLocalAddress && !gw.isLoopbackAddress) {
                    gw.hostAddress
                } else null
            }
            .distinct()
            .sorted()
        val dns = props.dnsServers
            .mapNotNull { addr -> addr.hostAddress?.takeIf { it.isNotBlank() } }
            .distinct()
            .sorted()
        return buildSignature(transport, ipv4Subnets, gateways, dns, props.domains.orEmpty())
    }

    internal fun ipv4Cidr(bytes: ByteArray, prefixLength: Int): String? {
        if (bytes.size != 4 || prefixLength !in 0..32) return null
        var value = 0
        for (i in 0..3) value = (value shl 8) or (bytes[i].toInt() and 0xff)
        val mask = if (prefixLength == 0) 0 else (-1 shl (32 - prefixLength))
        val masked = value and mask
        val a = (masked ushr 24) and 0xff
        val b = (masked ushr 16) and 0xff
        val c = (masked ushr 8) and 0xff
        val d = masked and 0xff
        return "$a.$b.$c.$d/$prefixLength"
    }

    fun buildSignature(
        transport: String,
        ipv4Subnets: List<String>,
        gateways: List<String>,
        dnsServers: List<String>,
        domains: String = "",
    ): AllowedNetwork? {
        val subnets = ipv4Subnets.map(String::trim).filter(String::isNotBlank).distinct().sorted()
        val gws = gateways.map(String::trim).filter(String::isNotBlank).distinct().sorted()
        val dns = dnsServers.map(String::trim).filter(String::isNotBlank).distinct().sorted()
        val domain = domains.trim().lowercase()
        if (subnets.isEmpty() && gws.isEmpty() && dns.isEmpty() && domain.isEmpty()) return null
        val id = listOf(
            "t=$transport",
            "s=${subnets.joinToString(",")}",
            "g=${gws.joinToString(",")}",
            "d=${dns.joinToString(",")}",
            "dom=$domain",
        ).joinToString("|")
        val typeLabel = when (transport) {
            "vpn" -> "VPN"
            "ethernet" -> "Ethernet"
            else -> "Wi-Fi"
        }
        val primary = subnets.firstOrNull() ?: gws.firstOrNull() ?: dns.firstOrNull() ?: domain
        val extra = when {
            transport == "vpn" && dns.isNotEmpty() && primary != dns.first() -> "DNS ${dns.first()}"
            gws.isNotEmpty() && primary != gws.first() -> "gw ${gws.first()}"
            dns.isNotEmpty() && primary != dns.first() -> "DNS ${dns.first()}"
            domain.isNotEmpty() && primary != domain -> domain
            else -> null
        }
        val detail = listOfNotNull(primary, extra).joinToString(" · ")
        return AllowedNetwork(id = id, label = "$typeLabel ($detail)", transport = transport)
    }

    fun matches(current: AllowedNetwork?, allowed: List<AllowedNetwork>): Boolean {
        if (current == null) return false
        if (allowed.isEmpty()) return true
        return allowed.any { it.id == current.id }
    }

    fun loadAllowed(context: Context): List<AllowedNetwork> {
        val raw = context.getSharedPreferences(MusicNotificationRules.PREFERENCES, Context.MODE_PRIVATE)
            .getString(ALLOWED_NETWORKS, null) ?: return emptyList()
        return decode(raw)
    }

    fun saveAllowed(context: Context, networks: List<AllowedNetwork>) {
        context.getSharedPreferences(MusicNotificationRules.PREFERENCES, Context.MODE_PRIVATE)
            .edit().putString(ALLOWED_NETWORKS, encode(networks.take(MAX_ALLOWED))).apply()
    }

    fun addAllowed(existing: List<AllowedNetwork>, network: AllowedNetwork): List<AllowedNetwork> =
        (existing.filterNot { it.id == network.id } + network).takeLast(MAX_ALLOWED)

    fun removeAllowed(existing: List<AllowedNetwork>, id: String): List<AllowedNetwork> =
        existing.filterNot { it.id == id }

    internal fun encode(networks: List<AllowedNetwork>): String {
        val array = JSONArray()
        networks.forEach { item ->
            array.put(
                JSONObject()
                    .put("id", item.id)
                    .put("label", item.label)
                    .put("transport", item.transport),
            )
        }
        return array.toString()
    }

    internal fun decode(raw: String): List<AllowedNetwork> {
        val array = runCatching { JSONArray(raw) }.getOrNull() ?: return emptyList()
        val result = mutableListOf<AllowedNetwork>()
        for (i in 0 until array.length()) {
            val obj = array.optJSONObject(i) ?: continue
            val id = obj.optString("id").trim()
            val label = obj.optString("label").trim()
            val transport = obj.optString("transport").trim()
            if (id.isNotEmpty() && label.isNotEmpty() && transport.isNotEmpty()) {
                result += AllowedNetwork(id, label, transport)
            }
        }
        return result
    }
}
