import os
import asyncio
import logging
from datetime import datetime
import httpx
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    JobQueue,
)

# ── Configurazione ──────────────────────────────────────────────
TOKEN = os.environ["TELEGRAM_TOKEN"]   # imposta su Railway come variabile d'ambiente
CHAT_ID = os.environ["CHAT_ID"]        # il tuo chat ID (ottienilo con /start)

COINGECKO_URL = "https://api.coingecko.com/api/v3"
ALERT_CHANGE_THRESHOLD = 5.0           # alert se prezzo cambia del 5%

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Stato in memoria ────────────────────────────────────────────
last_price: float | None = None        # prezzo all'ultimo check per alert %


# ── Funzioni API ────────────────────────────────────────────────
async def get_sol_price() -> dict:
    """Restituisce prezzo, variazione 24h e volume di SOL."""
    async with httpx.AsyncClient() as client:
        r = await client.get(
            f"{COINGECKO_URL}/simple/price",
            params={
                "ids": "solana",
                "vs_currencies": "eur",
                "include_24hr_change": "true",
                "include_24hr_vol": "true",
            },
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()["solana"]
        return {
            "price": data["eur"],
            "change_24h": data["eur_24h_change"],
            "volume_24h": data["eur_24h_vol"],
        }


async def get_sol_ohlc() -> list:
    """Restituisce i dati OHLC delle ultime 24h (per RSI)."""
    async with httpx.AsyncClient() as client:
        r = await client.get(
            f"{COINGECKO_URL}/coins/solana/ohlc",
            params={"vs_currency": "eur", "days": "1"},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()  # [[timestamp, open, high, low, close], ...]


# ── Calcolo RSI ─────────────────────────────────────────────────
def compute_rsi(ohlc_data: list, period: int = 14) -> float | None:
    closes = [candle[4] for candle in ohlc_data]
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def rsi_signal(rsi: float) -> str:
    if rsi < 30:
        return "🟢 COMPRA (RSI ipervenduto)"
    elif rsi > 70:
        return "🔴 VENDI (RSI ipercomprato)"
    else:
        return "🟡 ATTENDI (RSI neutro)"


# ── Comandi Telegram ────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.message.reply_text(
        f"👋 Benvenuto nel bot SOL Monitor!\n\n"
        f"Il tuo Chat ID è: <code>{chat_id}</code>\n\n"
        "Comandi disponibili:\n"
        "/prezzo — prezzo attuale di SOL\n"
        "/segnale — segnale compra/vendi (RSI)\n"
        "/riepilogo — riepilogo completo\n"
        "/help — mostra questo messaggio",
        parse_mode="HTML",
    )


async def cmd_prezzo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        d = await get_sol_price()
        emoji = "📈" if d["change_24h"] >= 0 else "📉"
        sign = "+" if d["change_24h"] >= 0 else ""
        await update.message.reply_text(
            f"{emoji} <b>Solana (SOL)</b>\n\n"
            f"💶 Prezzo: <b>€{d['price']:.2f}</b>\n"
            f"📊 Variazione 24h: {sign}{d['change_24h']:.2f}%\n"
            f"🕐 {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Errore nel recupero del prezzo: {e}")


async def cmd_segnale(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        ohlc = await get_sol_ohlc()
        rsi = compute_rsi(ohlc)
        if rsi is None:
            await update.message.reply_text("⚠️ Dati insufficienti per calcolare RSI.")
            return
        signal = rsi_signal(rsi)
        await update.message.reply_text(
            f"📡 <b>Segnale RSI — SOL</b>\n\n"
            f"RSI (14): <b>{rsi}</b>\n"
            f"Segnale: {signal}\n\n"
            f"<i>RSI &lt; 30 = possibile rimbalzo (compra)\n"
            f"RSI &gt; 70 = possibile correzione (vendi)</i>",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Errore nel calcolo RSI: {e}")


async def cmd_riepilogo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        d = await get_sol_price()
        ohlc = await get_sol_ohlc()
        rsi = compute_rsi(ohlc)
        emoji = "📈" if d["change_24h"] >= 0 else "📉"
        sign = "+" if d["change_24h"] >= 0 else ""
        signal = rsi_signal(rsi) if rsi else "N/D"
        await update.message.reply_text(
            f"📋 <b>Riepilogo SOL</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"💶 Prezzo:       <b>€{d['price']:.2f}</b>\n"
            f"{emoji} Variazione 24h: {sign}{d['change_24h']:.2f}%\n"
            f"📊 RSI (14):    {rsi if rsi else 'N/D'}\n"
            f"🎯 Segnale:     {signal}\n"
            f"━━━━━━━━━━━━━━━\n"
            f"🕐 {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Errore: {e}")


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_start(update, ctx)


# ── Job: alert variazione % ──────────────────────────────────────
async def job_alert_price(ctx: ContextTypes.DEFAULT_TYPE):
    global last_price
    try:
        d = await get_sol_price()
        current = d["price"]
        if last_price is not None:
            change = ((current - last_price) / last_price) * 100
            if abs(change) >= ALERT_CHANGE_THRESHOLD:
                emoji = "🚀" if change > 0 else "⚠️"
                sign = "+" if change > 0 else ""
                await ctx.bot.send_message(
                    chat_id=CHAT_ID,
                    text=(
                        f"{emoji} <b>ALERT SOL</b>\n\n"
                        f"Il prezzo è cambiato del {sign}{change:.1f}% nell'ultima ora!\n"
                        f"💶 Prezzo attuale: <b>€{current:.2f}</b>\n"
                        f"💶 Prezzo precedente: €{last_price:.2f}"
                    ),
                    parse_mode="HTML",
                )
        last_price = current
    except Exception as e:
        logger.error(f"job_alert_price error: {e}")


# ── Job: riepilogo giornaliero ───────────────────────────────────
async def job_daily_summary(ctx: ContextTypes.DEFAULT_TYPE):
    try:
        d = await get_sol_price()
        ohlc = await get_sol_ohlc()
        rsi = compute_rsi(ohlc)
        emoji = "📈" if d["change_24h"] >= 0 else "📉"
        sign = "+" if d["change_24h"] >= 0 else ""
        signal = rsi_signal(rsi) if rsi else "N/D"
        await ctx.bot.send_message(
            chat_id=CHAT_ID,
            text=(
                f"🌅 <b>Riepilogo Giornaliero SOL</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"💶 Prezzo:        <b>€{d['price']:.2f}</b>\n"
                f"{emoji} Variazione 24h:  {sign}{d['change_24h']:.2f}%\n"
                f"📊 RSI (14):     {rsi if rsi else 'N/D'}\n"
                f"🎯 Segnale:      {signal}\n"
                f"━━━━━━━━━━━━━━━\n"
                f"🕐 {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"job_daily_summary error: {e}")


# ── Job: segnale RSI automatico ogni 4 ore ───────────────────────
async def job_auto_rsi(ctx: ContextTypes.DEFAULT_TYPE):
    try:
        d = await get_sol_price()
        ohlc = await get_sol_ohlc()
        rsi = compute_rsi(ohlc)
        if rsi is None:
            return
        signal = rsi_signal(rsi)
        emoji = "📈" if d["change_24h"] >= 0 else "📉"
        sign = "+" if d["change_24h"] >= 0 else ""
        await ctx.bot.send_message(
            chat_id=CHAT_ID,
            text=(
                f"📡 <b>Aggiornamento RSI — SOL</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"💶 Prezzo:      <b>€{d['price']:.2f}</b>\n"
                f"{emoji} Variazione 24h: {sign}{d['change_24h']:.2f}%\n"
                f"📊 RSI (14):   <b>{rsi}</b>\n"
                f"🎯 Segnale:    {signal}\n"
                f"━━━━━━━━━━━━━━━\n"
                f"🕐 {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"job_auto_rsi error: {e}")


# ── Main ─────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(TOKEN).build()

    # Comandi
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("prezzo", cmd_prezzo))
    app.add_handler(CommandHandler("segnale", cmd_segnale))
    app.add_handler(CommandHandler("riepilogo", cmd_riepilogo))
    app.add_handler(CommandHandler("help", cmd_help))

    # Job ogni ora: controlla variazione prezzo (alert solo se cambia del 5%+)
    app.job_queue.run_repeating(job_alert_price, interval=3600, first=10)

    # Job ogni 4 ore: invia segnale RSI automaticamente
    app.job_queue.run_repeating(job_auto_rsi, interval=4 * 3600, first=20)

    # Job ogni giorno alle 08:00: riepilogo completo
    app.job_queue.run_daily(
        job_daily_summary,
        time=datetime.strptime("08:00", "%H:%M").time(),
    )

    logger.info("Bot avviato ✅")
    app.run_polling()


if __name__ == "__main__":
    main()
