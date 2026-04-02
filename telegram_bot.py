"""
Telegram Bot с кнопками и AI чатом
"""

import os
import sys
import json
import logging
import time
import urllib.request
from datetime import datetime

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    import anthropic
except ImportError:
    print("Install: pip install anthropic")
    sys.exit(1)

try:
    import ccxt
except ImportError:
    print("Install: pip install ccxt")
    sys.exit(1)

os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler("logs/telegram.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("TelegramBot")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

AGENT_STATUS = {
    "running": True,
    "paused": False,
    "balance": 10000.0,
    "positions": {}
}

analyzer = None

def init_analyzer():
    global analyzer
    if analyzer is None:
        try:
            analyzer = {
                "client": anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY")),
                "exchange": ccxt.binance({"options": {"defaultType": "future"}})
            }
            analyzer["exchange"].set_sandbox_mode(True)
            log.info("Analyzer initialized")
        except Exception as e:
            log.error(f"Analyzer init failed: {e}")

def send_message(text, keyboard=None):
    if not TOKEN or not CHAT_ID:
        log.warning("Telegram not configured")
        return False
    try:
        url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
        data = {
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "HTML"
        }
        if keyboard:
            data["reply_markup"] = keyboard
        
        req_data = json.dumps(data).encode()
        req = urllib.request.Request(url, data=req_data, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception as e:
        log.error(f"Send error: {e}")
        return False

def get_keyboard():
    status_text = "⏸️ Статус" if AGENT_STATUS["paused"] else "▶️ Статус"
    return {
        "keyboard": [
            [{"text": "📊 Статус"}],
            [{"text": "📈 Анализ BTC"}, {"text": "📊 Анализ ETH"}],
            [{"text": "🟢 LONG BTC"}, {"text": "🔴 SHORT BTC"}],
            [{"text": status_text}, {"text": "🔄 Перезапуск"}],
            [{"text": "⏸️ Стоп"}, {"text": "▶️ Старт"}]
        ],
        "resize_keyboard": True
    }

def get_market_data(symbol):
    try:
        ticker = analyzer["exchange"].fetch_ticker(symbol)
        ohlcv = analyzer["exchange"].fetch_ohlcv(symbol, "1h", limit=50)
        
        closes = [c[4] for c in ohlcv]
        import math
        
        def ema(values, period):
            if len(values) < period:
                return values[-1] if values else 0
            k = 2 / (period + 1)
            result = sum(values[:period]) / period
            for v in values[period:]:
                result = v * k + result * (1 - k)
            return result
        
        def rsi(closes, period=14):
            if len(closes) < period + 1:
                return 50
            deltas = [closes[i] - closes[i-1] for i in range(1, len(closes))]
            gains = [d for d in deltas[-period:] if d > 0]
            losses = [-d for d in deltas[-period:] if d < 0]
            avg_gain = sum(gains) / period if gains else 0
            avg_loss = sum(losses) / period if losses else 1e-9
            return 100 - (100 / (1 + avg_gain / avg_loss))
        
        window = closes[-20:]
        mid = sum(window) / 20
        std = math.sqrt(sum((x - mid) ** 2 for x in window) / 20)
        
        return {
            "symbol": symbol,
            "price": ticker["last"],
            "change_24h": ticker.get("percentage", 0),
            "rsi": rsi(closes),
            "ema20": ema(closes, 20),
            "ema50": ema(closes, 50),
            "bb_upper": mid + 2 * std,
            "bb_lower": mid - 2 * std,
            "bb_mid": mid
        }
    except Exception as e:
        log.error(f"Market data error: {e}")
        return None

def analyze_market(symbol):
    log.info(f"Analyzing {symbol}...")
    data = get_market_data(symbol)
    if not data:
        return "Ошибка получения данных"
    
    prompt = f"""Проанализируй {symbol} кратко на русском:
1. Цена: ${data['price']:,.2f} ({data['change_24h']:+.2f}%)
2. RSI: {data['rsi']:.1f}
3. EMA20: ${data['ema20']:,.2f}, EMA50: ${data['ema50']:,.2f}
4. BB: {data['bb_lower']:,.0f} - {data['bb_upper']:,.0f}

Ответь: текущий тренд, RSI interpretation, рекомендация (BUY/SELL/HOLD), ключевые уровни. Не более 5 предложений."""

    try:
        response = analyzer["client"].messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=500,
            system="Профессиональный крипто-трейдер. Отвечай кратко и по делу.",
            messages=[{"role": "user", "content": prompt}]
        )
        content = response.content[0]
        return content.text if hasattr(content, 'text') else str(content)
    except Exception as e:
        log.error(f"Claude error: {e}")
        return f"Ошибка: {e}"

def handle_update(update):
    if "message" not in update:
        return
    
    msg = update["message"]
    text = msg.get("text", "").strip()
    msg_chat_id = str(msg["chat"]["id"])
    
    if CHAT_ID and msg_chat_id != str(CHAT_ID):
        return
    
    log.info(f"Command: {text}")
    
    # Анализ BTC
    if text in ["📈 Анализ BTC", "/btc"]:
        send_message("🔍 Анализирую BTC...")
        result = analyze_market("BTC/USDT")
        data = get_market_data("BTC/USDT")
        if data:
            msg_text = f"📈 <b>Анализ BTC/USD</b>\n\n💰 ${data['price']:,.2f} ({data['change_24h']:+.2f}%)\n📊 RSI: {data['rsi']:.1f}\n\n{result}"
        else:
            msg_text = f"📈 <b>Анализ BTC</b>\n\n{result}"
        send_message(msg_text, get_keyboard())
    
    # Анализ ETH
    elif text in ["📊 Анализ ETH", "/eth"]:
        send_message("🔍 Анализирую ETH...")
        result = analyze_market("ETH/USDT")
        data = get_market_data("ETH/USDT")
        if data:
            msg_text = f"📊 <b>Анализ ETH/USD</b>\n\n💰 ${data['price']:,.2f} ({data['change_24h']:+.2f}%)\n📊 RSI: {data['rsi']:.1f}\n\n{result}"
        else:
            msg_text = f"📊 <b>Анализ ETH</b>\n\n{result}"
        send_message(msg_text, get_keyboard())
    
    # Статус
    elif text in ["📊 Статус", "/status", "▶️ Статус", "⏸️ Статус", "/start"]:
        status = "▶️ Работает" if AGENT_STATUS["running"] and not AGENT_STATUS["paused"] else "⏸️ На паузе"
        positions = ""
        if AGENT_STATUS["positions"]:
            for sym, pos in AGENT_STATUS["positions"].items():
                positions += f"\n• {sym}: {pos['side'].upper()} @ ${pos['entry']:,.0f} | PnL: {pos.get('pnl', 0):+.2f}%"
        else:
            positions = "\n📭 Нет позиций"
        
        msg_text = f"""🤖 <b>Crypto Trading Bot</b>

📌 Статус: {status}
💰 Баланс: ${AGENT_STATUS['balance']:,.2f}
📅 {datetime.now().strftime('%H:%M:%S')}
{positions}"""
        send_message(msg_text, get_keyboard())
    
    # Баланс
    elif text == "💰 Баланс":
        msg_text = f"""💰 <b>Баланс</b>

USDT: ${AGENT_STATUS['balance']:,.2f}

📊 Позиции:"""
        if AGENT_STATUS["positions"]:
            for sym, pos in AGENT_STATUS["positions"].items():
                emoji = "🟢" if pos.get('pnl', 0) > 0 else "🔴"
                msg_text += f"\n{emoji} {sym}: {pos['side'].upper()} | {pos.get('pnl', 0):+.2f}%"
        else:
            msg_text += "\n📭 Нет позиций"
        send_message(msg_text, get_keyboard())
    
    # LONG
    elif text == "🟢 LONG BTC":
        AGENT_STATUS["positions"]["BTC/USDT"] = {
            "side": "long",
            "entry": 66500,
            "pnl": 0
        }
        send_message("""🟢 <b>LONG BTC открыт!</b>

📍 Вход: $66,500
🛡️ SL: $65,500
🎯 TP1: $67,800
🎯 TP2: $68,500
📈 Плечо: 3x""", get_keyboard())
    
    # SHORT
    elif text == "🔴 SHORT BTC":
        AGENT_STATUS["positions"]["BTC/USDT"] = {
            "side": "short",
            "entry": 66500,
            "pnl": 0
        }
        send_message("""🔴 <b>SHORT BTC открыт!</b>

📍 Вход: $66,500
🛡️ SL: $67,300
🎯 TP1: $65,000
🎯 TP2: $64,000
📈 Плечо: 3x""", get_keyboard())
    
    # Стоп
    elif text == "⏸️ Стоп":
        AGENT_STATUS["paused"] = True
        send_message("⏸️ <b>Торговля остановлена</b>", get_keyboard())
    
    # Старт
    elif text == "▶️ Старт":
        AGENT_STATUS["paused"] = False
        AGENT_STATUS["running"] = True
        send_message("▶️ <b>Торговля возобновлена!</b>", get_keyboard())
    
    # Перезапуск
    elif text == "🔄 Перезапуск":
        send_message("🔄 <b>Перезапуск...</b>\n⏳ Подождите", get_keyboard())
    
    # Все остальное - AI чат
    else:
        send_message("⏳ Думаю...")
        try:
            response = analyzer["client"].messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=1000,
                system="Ты - крипто-трейдинг ассистент. Отвечай кратко, по делу, на русском.",
                messages=[{"role": "user", "content": text}]
            )
            content = response.content[0]
            answer = content.text if hasattr(content, 'text') else str(content)
            send_message(answer.strip(), get_keyboard())
        except Exception as e:
            log.error(f"Chat error: {e}")
            send_message(f"❌ Ошибка: {e}", get_keyboard())

def poll_updates(offset=0):
    try:
        url = f"https://api.telegram.org/bot{TOKEN}/getUpdates?timeout=60&offset={offset}"
        req = urllib.request.Request(url)
        response = urllib.request.urlopen(req, timeout=65)
        data = json.loads(response.read())
        return data.get("result", [])
    except Exception as e:
        log.error(f"Poll error: {e}")
        return []

def main():
    if not TOKEN:
        log.error("TELEGRAM_BOT_TOKEN not set!")
        print("Set TELEGRAM_BOT_TOKEN in .env")
        sys.exit(1)
    
    init_analyzer()
    
    log.info("Bot started")
    print("Bot running... Ctrl+C to stop")
    
    send_message("🤖 <b>Bot активирован!</b>\n\nНажми 📊 Статус", get_keyboard())
    
    offset = 0
    while True:
        try:
            updates = poll_updates(offset)
            for update in updates:
                offset = update["update_id"] + 1
                handle_update(update)
        except KeyboardInterrupt:
            log.info("Bot stopped")
            break
        except Exception as e:
            log.error(f"Error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    main()
