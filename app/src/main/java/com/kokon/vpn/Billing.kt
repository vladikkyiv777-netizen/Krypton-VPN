package com.kokon.vpn

import android.app.Activity
import com.android.billingclient.api.*

/** Подписка через Google Play. Данные карты приложение не видит. */
class Billing(private val activity: Activity, private val onState: (State) -> Unit) : PurchasesUpdatedListener {
    data class State(val plus: Boolean = false, val price: String = "", val trial: Boolean = false, val canBuy: Boolean = false, val token: String = "")

    private var state = State()
    private var details: ProductDetails? = null
    private var offerToken: String? = null

    private val client = BillingClient.newBuilder(activity)
        .setListener(this)
        .enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build())
        .enableAutoServiceReconnection()
        .build()

    fun start() = client.startConnection(object : BillingClientStateListener {
        override fun onBillingSetupFinished(result: BillingResult) {
            if (result.responseCode == BillingClient.BillingResponseCode.OK) refresh()
            else publish()
        }
        override fun onBillingServiceDisconnected() {}
    })

    fun refresh() {
        if (!client.isReady) return publish()
        loadProduct()
        loadPurchases()
    }

    private fun loadProduct() {
        val product = QueryProductDetailsParams.Product.newBuilder()
            .setProductId(PRODUCT_ID).setProductType(BillingClient.ProductType.SUBS).build()
        val params = QueryProductDetailsParams.newBuilder().setProductList(listOf(product)).build()
        client.queryProductDetailsAsync(params) { _, result ->
            details = result.productDetailsList.firstOrNull()
            // Play отдаёт только те предложения, на которые пользователь имеет право.
            val offers = details?.subscriptionOfferDetails.orEmpty()
            val offer = offers.firstOrNull { o -> o.pricingPhases.pricingPhaseList.any { it.priceAmountMicros == 0L } }
                ?: offers.firstOrNull()
            offerToken = offer?.offerToken
            val phases = offer?.pricingPhases?.pricingPhaseList.orEmpty()
            state = state.copy(
                price = phases.lastOrNull()?.formattedPrice.orEmpty(),
                trial = phases.any { it.priceAmountMicros == 0L },
                canBuy = offer != null && (BuildConfig.DEBUG || BuildConfig.VPN_READY),
            )
            publish()
        }
    }

    private fun loadPurchases() {
        val params = QueryPurchasesParams.newBuilder().setProductType(BillingClient.ProductType.SUBS).build()
        client.queryPurchasesAsync(params) { result, purchases ->
            if (result.responseCode == BillingClient.BillingResponseCode.OK) handle(purchases)
        }
    }

    fun buy() {
        val product = details ?: return
        val token = offerToken ?: return
        if (!state.canBuy || state.plus) return
        val item = BillingFlowParams.ProductDetailsParams.newBuilder()
            .setProductDetails(product).setOfferToken(token).build()
        client.launchBillingFlow(activity,
            BillingFlowParams.newBuilder().setProductDetailsParamsList(listOf(item)).build())
    }

    override fun onPurchasesUpdated(result: BillingResult, purchases: MutableList<Purchase>?) {
        if (result.responseCode == BillingClient.BillingResponseCode.OK && purchases != null) handle(purchases)
        else refresh()
    }

    private fun handle(purchases: List<Purchase>) {
        // PENDING не даёт доступа. Токен покупки проверяет сервер (Account.purchase).
        val active = purchases.filter { PRODUCT_ID in it.products && it.purchaseState == Purchase.PurchaseState.PURCHASED }
        // Без подтверждения в течение 3 дней Google возвращает деньги.
        active.filterNot { it.isAcknowledged }.forEach {
            client.acknowledgePurchase(
                AcknowledgePurchaseParams.newBuilder().setPurchaseToken(it.purchaseToken).build()
            ) {}
        }
        state = state.copy(plus = active.isNotEmpty(), token = active.firstOrNull()?.purchaseToken.orEmpty())
        publish()
    }

    private fun publish() = activity.runOnUiThread { onState(state) }

    fun close() = client.endConnection()

    companion object { const val PRODUCT_ID = "krypton_plus" }
}
