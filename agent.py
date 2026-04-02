"""
╔══════════════════════════════════════════════════════════════════╗
║           CRYPTO FUTURES AI AGENT — ПОЛНАЯ ВЕРСИЯ              ║
║           Powered by Claude claude-sonnet-4-20250514            ║
╚══════════════════════════════════════════════════════════════════╝

УСТАНОВКА:
    pip install anthropic ccxt python-dotenv

НАСТРОЙКА (создай файл .env рядом с этим файлом):
    ANTHROPIC_API_KEY=sk-ant-…
    EXCHANGE=binance
    EXCHANGE_API_KEY=your_key
    EXCHANGE_SECRET=your_secret
    DRY_RUN=true          ← НАЧНИ С СИМУЛЯЦИИ!
    USE_TESTNET=true
    SYMBOLS=BTC/USDT,ETH/USDT
    LOOP_INTERVAL_SEC=3600
    TELEGRAM_BOT_TOKEN=   (опционально)
    TELEGRAM_CHAT_ID=     (опционально)

ЗАПУСК:
    python crypto_agent.py          ← торговый агент
    python crypto_agent.py backtest ← бэктест стратегии

⚠️  ПРЕДУПРЕЖДЕНИЕ: крипто-фьючерсы — высокий риск.
    Сначала тестируй на testnet минимум 2-4 недели.
"""

import os
import sys
import time
import json
import logging
import urllib.request
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional, List

try:
    import anthropic
except ImportError:
    print("❌ Установи зависимости: pip install anthropic ccxt python-dotenv")
    sys.exit(1)

try:
    import ccxt
except ImportError:
    print("❌ Установи зависимости: pip install anthropic ccxt python-dotenv")
    sys.exit(1)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler("logs/agent.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("CryptoAgent")


@dataclass
class MarketSnapshot:
    symbol: str
    timestamp: str
    price: float
    volume_24h: float
    change_24h: float
    funding_rate: float
    open_interest: float
    bid: float
    ask: float
    spread_pct: float
    rsi_14: float
    macd: float
    macd_signal: float
    macd_hist: float
    ema_20: float
    ema_50: float
    ema_200: float
    bb_upper: float
    bb_lower: float
    bb_mid: float
    atr_14: float
    volume_sma_20: float
    candles_1h: list
    candles_4h: list


@dataclass
class TradeSignal:
    action: str
    confidence: float
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    leverage: int
    position_size_pct: float
    reasoning: str
    risk_reward: float
    timeframe: str


@dataclass
class Position:
    symbol: str
    side: str
    entry_price: float
    size: float
    leverage: int
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    opened_at: str
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0


@dataclass
class RiskConfig:
    max_risk_per_trade_pct: float = 2.0
    max_daily_loss_pct: float = 6.0
    max_leverage: int = 5
    min_risk_reward: float = 1.5
    min_confidence: float = 0.65
    max_concurrent_positions: int = 3
    max_spread_pct: float = 0.1
    max_funding_for_long: float = 0.05
    min_funding_for_short: float = -0.05


@dataclass
class BacktestTrade:
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    leverage: int
    entry_idx: int
    exit_idx: int
    pnl_pct: float
    pnl_usd: float
    reason: str


@dataclass
class BacktestResult:
    symbol: str
    total_trades: int
    win_trades: int
    loss_trades: int
    win_rate: float
    total_pnl_pct: float
    total_pnl_usd: float
    max_drawdown_pct: float
    sharpe_ratio: float
    profit_factor: float
    avg_win_pct: float
    avg_loss_pct: float
    best_trade_pct: float
    worst_trade_pct: float
    trades: List[BacktestTrade] = field(default_factory=list)


class TechnicalAnalysis:
    @staticmethod
    def ema(values: list, period: int) -> float:
        if len(values) < period:
            return values[-1] if values else 0.0
        k = 2 / (period + 1)
        result = sum(values[:period]) / period
        for v in values[period:]:
            result = v * k + result * (1 - k)
        return round(result, 6)

    @staticmethod
    def rsi(closes: list, period: int = 14) -> float:
        if len(closes) < period + 1:
            return 50.0
        deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
        gains = [d for d in deltas[-period:] if d > 0]
        losses = [-d for d in deltas[-period:] if d < 0]
        avg_gain = sum(gains) / period if gains else 0.0
        avg_loss = sum(losses) / period if losses else 1e-9
        rs = avg_gain / avg_loss
        return round(100 - (100 / (1 + rs)), 2)

    @staticmethod
    def macd(closes: list) -> tuple:
        if len(closes) < 26:
            return 0.0, 0.0, 0.0
        ema12 = TechnicalAnalysis.ema(closes, 12)
        ema26 = TechnicalAnalysis.ema(closes, 26)
        macd_line = ema12 - ema26
        signal = macd_line * 0.9
        histogram = macd_line - signal
        return round(macd_line, 6), round(signal, 6), round(histogram, 6)

    @staticmethod
    def bollinger_bands(closes: list, period: int = 20, std_dev: float = 2.0) -> tuple:
        if len(closes) < period:
            c = closes[-1]
            return c * 1.02, c, c * 0.98
        window = closes[-period:]
        mid = sum(window) / period
        variance = sum((x - mid) ** 2 for x in window) / period
        std = variance ** 0.5
        return round(mid + std_dev * std, 6), round(mid, 6), round(mid - std_dev * std, 6)

    @staticmethod
    def atr(highs: list, lows: list, closes: list, period: int = 14) -> float:
        if len(closes) < 2:
            return 0.0
        trs = []
        for i in range(1, min(period + 1, len(closes))):
            tr = max(
                highs[-i] - lows[-i],
                abs(highs[-i] - closes[-i - 1]),
                abs(lows[-i] - closes[-i - 1]),
            )
            trs.append(tr)
        return round(sum(trs) / len(trs), 6) if trs else 0.0


class DataFetcher:
    def __init__(self, exchange: ccxt.Exchange):
        self.exchange = exchange
        self.ta = TechnicalAnalysis()

    def fetch(self, symbol: str) -> MarketSnapshot:
        log.info(f"📊 Получаю данные для {symbol}...")

        ticker = self.exchange.fetch_ticker(symbol)
        ohlcv1h = self.exchange.fetch_ohlcv(symbol, "1h", limit=210)
        ohlcv4h = self.exchange.fetch_ohlcv(symbol, "4h", limit=50)

        try:
            fr = self.exchange.fetch_funding_rate(symbol)
            funding_rate = fr.get("fundingRate", 0) or 0.0
        except Exception:
            funding_rate = 0.0

        try:
            oi = self.exchange.fetch_open_interest(symbol)
            open_interest = oi.get("openInterestAmount", 0) or 0.0
        except Exception:
            open_interest = 0.0

        closes = [c[4] for c in ohlcv1h]
        highs = [c[2] for c in ohlcv1h]
        lows = [c[3] for c in ohlcv1h]
        vols = [c[5] for c in ohlcv1h]

        rsi = self.ta.rsi(closes)
        macd, macd_sig, macd_hist = self.ta.macd(closes)
        bb_upper, bb_mid, bb_lower = self.ta.bollinger_bands(closes)
        ema20 = self.ta.ema(closes, 20)
        ema50 = self.ta.ema(closes, 50)
        ema200 = self.ta.ema(closes, 200)
        atr = self.ta.atr(highs, lows, closes)
        vol_sma20 = sum(vols[-20:]) / 20 if len(vols) >= 20 else vols[-1]

        bid = ticker.get("bid", ticker["last"]) or ticker["last"]
        ask = ticker.get("ask", ticker["last"]) or ticker["last"]
        spread_pct = round((ask - bid) / bid * 100, 4) if bid else 0.0

        return MarketSnapshot(
            symbol=symbol,
            timestamp=datetime.now(timezone.utc).isoformat(),
            price=ticker["last"],
            volume_24h=ticker.get("quoteVolume", 0),
            change_24h=ticker.get("percentage", 0),
            funding_rate=funding_rate,
            open_interest=open_interest,
            bid=bid, ask=ask, spread_pct=spread_pct,
            rsi_14=rsi,
            macd=macd, macd_signal=macd_sig, macd_hist=macd_hist,
            ema_20=ema20, ema_50=ema50, ema_200=ema200,
            bb_upper=bb_upper, bb_lower=bb_lower, bb_mid=bb_mid,
            atr_14=atr, volume_sma_20=vol_sma20,
            candles_1h=[
                [round(c[1], 2), round(c[2], 2), round(c[3], 2), round(c[4], 2), round(c[5], 0)]
                for c in ohlcv1h[-10:]
            ],
            candles_4h=[
                [round(c[1], 2), round(c[2], 2), round(c[3], 2), round(c[4], 2), round(c[5], 0)]
                for c in ohlcv4h[-5:]
            ],
        )


class ClaudeAgent:
    SYSTEM_PROMPT = """Ты профессиональный алго-трейдер крипто-фьючерсов с 10-летним опытом.

Твоя задача — анализировать рыночные данные и выдавать ТОЧНЫЕ торговые сигналы.

ПРАВИЛА:
1. Никогда не торгуй против явного тренда (EMA200)
2. RSI < 30 = перепродан (потенциальный LONG), RSI > 70 = перекуплен (потенциальный SHORT)
3. Funding rate > 0.05% = рынок перегрет лонгами → осторожно с LONG
4. ATR для стоп-лоссов: стоп = 1.5-2x ATR от входа
5. Минимальное R:R = 1.5
6. Плечо максимум 5x, при неопределённости — 1-2x
7. Лучше HOLD, чем убыточная сделка

ОТВЕТ — строго JSON без текста вне фигурных скобок:
{
"action": "BUY" | "SELL" | "HOLD" | "CLOSE_LONG" | "CLOSE_SHORT",
"confidence": 0.0-1.0,
"entry_price": число,
"stop_loss": число,
"take_profit_1": число,
"take_profit_2": число,
"leverage": 1-10,
"position_size_pct": 1-10,
"reasoning": "объяснение на русском (2-3 предложения)",
"risk_reward": число,
"timeframe": "краткосрочная" | "среднесрочная"
}"""

    def __init__(self):
        self.client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    def analyze(self, snapshot: MarketSnapshot, position: Optional[Position] = None) -> TradeSignal:
        log.info("🧠 Claude анализирует рынок...")

        pos_info = "Нет открытых позиций."
        if position:
            pos_info = (
                f"Открыта: {position.side.upper()} {position.symbol} "
                f"@ {position.entry_price}, PnL: {position.pnl_pct:+.2f}%, "
                f"SL: {position.stop_loss}, TP1: {position.take_profit_1}"
            )

        prompt = f"""АНАЛИЗ РЫНКА — {snapshot.symbol}

Время: {snapshot.timestamp}

═══ ЦЕНА И ОБЪЁМ ═══
Цена: ${snapshot.price:,.2f} | Изменение 24h: {snapshot.change_24h:+.2f}%
Объём 24h: ${snapshot.volume_24h:,.0f}
Bid/Ask: {snapshot.bid}/{snapshot.ask} | Спред: {snapshot.spread_pct}%

═══ ДЕРИВАТИВЫ ═══
Funding Rate: {snapshot.funding_rate:.4%} | Open Interest: {snapshot.open_interest:,.0f}

═══ ИНДИКАТОРЫ (1H) ═══
RSI(14): {snapshot.rsi_14}
MACD: {snapshot.macd:.4f} | Signal: {snapshot.macd_signal:.4f} | Hist: {snapshot.macd_hist:.4f}
EMA20: {snapshot.ema_20:,.2f} | EMA50: {snapshot.ema_50:,.2f} | EMA200: {snapshot.ema_200:,.2f}
BB: {snapshot.bb_upper:,.2f} / {snapshot.bb_mid:,.2f} / {snapshot.bb_lower:,.2f}
ATR(14): {snapshot.atr_14:,.2f} | Vol SMA20: {snapshot.volume_sma_20:,.0f}

═══ СВЕЧИ 1H [O,H,L,C,V] ═══
{json.dumps(snapshot.candles_1h, indent=2)}

═══ СВЕЧИ 4H [O,H,L,C,V] ═══
{json.dumps(snapshot.candles_4h, indent=2)}

═══ ПОЗИЦИЯ ═══
{pos_info}

JSON-сигнал:"""

        response = self.client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1000,
            system=self.SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = response.content[0].text.strip()
        if "```" in raw:
            raw = raw.split("```")[1].replace("json", "").strip()

        data = json.loads(raw)
        log.info(f"🎯 {data['action']} | Уверенность: {data['confidence']:.0%} | R:R {data.get('risk_reward','?')}")
        log.info(f"💬 {data['reasoning']}")
        return TradeSignal(**data)


class RiskManager:
    def __init__(self, config: RiskConfig = None):
        self.config = config or RiskConfig()
        self.daily_loss_pct = 0.0
        self.daily_trades = 0

    def validate_signal(
        self,
        signal: TradeSignal,
        balance: float,
        open_positions: list,
        spread_pct: float,
        funding_rate: float,
    ) -> tuple:
        cfg = self.config

        if signal.confidence < cfg.min_confidence:
            return False, f"Уверенность {signal.confidence:.0%} < {cfg.min_confidence:.0%}"

        if signal.action == "HOLD":
            return True, "HOLD"

        if signal.action in ("BUY", "SELL") and signal.risk_reward < cfg.min_risk_reward:
            return False, f"R:R {signal.risk_reward:.2f} < {cfg.min_risk_reward}"

        if self.daily_loss_pct <= -cfg.max_daily_loss_pct:
            return False, f"Дневной лимит убытков {cfg.max_daily_loss_pct}% исчерпан"

        if signal.leverage > cfg.max_leverage:
            signal.leverage = cfg.max_leverage
            log.warning(f"⚠️  Плечо снижено до {cfg.max_leverage}x")

        if len(open_positions) >= cfg.max_concurrent_positions and signal.action in ("BUY", "SELL"):
            return False, f"Лимит позиций {cfg.max_concurrent_positions} достигнут"

        if spread_pct > cfg.max_spread_pct:
            return False, f"Спред {spread_pct:.3f}% > {cfg.max_spread_pct}%"

        if signal.action == "BUY" and funding_rate > cfg.max_funding_for_long:
            return False, f"Funding {funding_rate:.4%} слишком высокий для LONG"
        if signal.action == "SELL" and funding_rate < cfg.min_funding_for_short:
            return False, f"Funding {funding_rate:.4%} слишком низкий для SHORT"

        if signal.entry_price and signal.stop_loss:
            sl_pct = abs(signal.entry_price - signal.stop_loss) / signal.entry_price
            if sl_pct > 0:
                risk_usd = balance * cfg.max_risk_per_trade_pct / 100
                max_by_risk = risk_usd / sl_pct / balance * 100
                max_by_config = signal.position_size_pct
                signal.position_size_pct = min(max_by_config, max_by_risk, 10.0)

        log.info(f"✅ Риск ОК | Размер: {signal.position_size_pct:.1f}% | Плечо: {signal.leverage}x")
        return True, "OK"

    def calculate_position_size(self, balance: float, signal: TradeSignal) -> float:
        return balance * (signal.position_size_pct / 100) * signal.leverage

    def update_daily_loss(self, pnl_pct: float):
        self.daily_loss_pct += pnl_pct
        self.daily_trades += 1
        log.info(f"📉 Дневной P&L: {self.daily_loss_pct:+.2f}% | Сделок: {self.daily_trades}")

    def reset_daily(self):
        self.daily_loss_pct = 0.0
        self.daily_trades = 0
        log.info("🔄 Дневной лимит сброшен")


class OrderExecutor:
    def __init__(self, exchange: ccxt.Exchange, dry_run: bool = True):
        self.exchange = exchange
        self.dry_run = dry_run
        self.open_positions: dict = {}
        mode = "🟡 СИМУЛЯЦИЯ" if dry_run else "🔴 РЕАЛЬНАЯ ТОРГОВЛЯ"
        log.info(f"OrderExecutor: {mode}")

    def get_balance(self) -> float:
        if self.dry_run:
            return 10000.0
        try:
            bal = self.exchange.fetch_balance()
            return float(bal["USDT"]["free"])
        except Exception as e:
            log.error(f"Ошибка баланса: {e}")
            return 0.0

    def execute(self, symbol: str, signal: TradeSignal, position_usd: float) -> Optional[dict]:
        if signal.action == "HOLD":
            log.info("⏸️  HOLD")
            return None

        current = self.open_positions.get(symbol)

        if signal.action in ("CLOSE_LONG", "CLOSE_SHORT") and current:
            return self._close_position(symbol, current)

        if current:
            if (current.side == "long" and signal.action == "SELL") or \
               (current.side == "short" and signal.action == "BUY"):
                log.info(f"↩️  Разворот — закрываю {current.side}")
                self._close_position(symbol, current)

        if signal.action in ("BUY", "SELL"):
            return self._open_position(symbol, signal, position_usd)
        return None

    def _open_position(self, symbol: str, signal: TradeSignal, position_usd: float) -> Optional[dict]:
        side = "long" if signal.action == "BUY" else "short"
        log.info(f"🚀 {side.upper()} {symbol} | ${position_usd:.0f} | {signal.leverage}x | вход {signal.entry_price}")

        if self.dry_run:
            order = {"id": f"DRY_{int(time.time())}", "symbol": symbol, "side": side,
                     "price": signal.entry_price, "dry_run": True}
        else:
            try:
                self.exchange.set_leverage(signal.leverage, symbol)
                amount = position_usd / signal.entry_price
                if side == "long":
                    order = self.exchange.create_market_buy_order(symbol, amount)
                else:
                    order = self.exchange.create_market_sell_order(symbol, amount)
                self._place_sl(symbol, side, amount, signal.stop_loss)
                self._place_tp(symbol, side, amount * 0.5, signal.take_profit_1)
                self._place_tp(symbol, side, amount * 0.5, signal.take_profit_2)
            except ccxt.BaseError as e:
                log.error(f"❌ Ошибка ордера: {e}")
                return None

        self.open_positions[symbol] = Position(
            symbol=symbol, side=side,
            entry_price=signal.entry_price,
            size=position_usd / signal.entry_price,
            leverage=signal.leverage,
            stop_loss=signal.stop_loss,
            take_profit_1=signal.take_profit_1,
            take_profit_2=signal.take_profit_2,
            opened_at=datetime.now(timezone.utc).isoformat(),
        )
        log.info(f"✅ Позиция открыта | SL: {signal.stop_loss} | TP1: {signal.take_profit_1} | TP2: {signal.take_profit_2}")
        return order

    def _close_position(self, symbol: str, position: Position) -> Optional[dict]:
        log.info(f"🔒 Закрываю {symbol} {position.side.upper()} | PnL: {position.pnl_pct:+.2f}%")
        if not self.dry_run:
            try:
                if position.side == "long":
                    self.exchange.create_market_sell_order(symbol, position.size)
                else:
                    self.exchange.create_market_buy_order(symbol, position.size)
                self.exchange.cancel_all_orders(symbol)
            except ccxt.BaseError as e:
                log.error(f"❌ Ошибка закрытия: {e}")
                return None
        self.open_positions.pop(symbol, None)
        return {"status": "closed", "symbol": symbol}

    def _place_sl(self, symbol: str, side: str, amount: float, price: float):
        try:
            close_side = "sell" if side == "long" else "buy"
            self.exchange.create_order(symbol, "stop_market", close_side, amount,
                                       params={"stopPrice": price, "reduceOnly": True})
            log.info(f"🛡️  SL @ {price}")
        except Exception as e:
            log.warning(f"⚠️  SL не установлен: {e}")

    def _place_tp(self, symbol: str, side: str, amount: float, price: float):
        try:
            close_side = "sell" if side == "long" else "buy"
            self.exchange.create_order(symbol, "take_profit_market", close_side, amount,
                                      params={"stopPrice": price, "reduceOnly": True})
            log.info(f"🎯 TP @ {price}")
        except Exception as e:
            log.warning(f"⚠️  TP не установлен: {e}")

    def update_pnl(self, symbol: str, current_price: float):
        pos = self.open_positions.get(symbol)
        if not pos:
            return
        if pos.side == "long":
            pnl = (current_price - pos.entry_price) / pos.entry_price * 100 * pos.leverage
        else:
            pnl = (pos.entry_price - current_price) / pos.entry_price * 100 * pos.leverage
        pos.pnl_pct = round(pnl, 2)
        pos.pnl_usd = round(pos.size * pos.entry_price * pnl / 100, 2)


def notify(msg: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        return
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data = json.dumps({"chat_id": chat, "text": msg, "parse_mode": "HTML"}).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        log.warning(f"Telegram: {e}")


class SimpleRuleStrategy:
    def __init__(self, leverage: int = 3):
        self.leverage = leverage
        self.ta = TechnicalAnalysis()

    def signal(self, closes, highs, lows, idx):
        if idx < 210:
            return {"action": "HOLD"}
        c = closes[max(0, idx - 210):idx + 1]
        h = highs[max(0, idx - 210):idx + 1]
        l = lows[max(0, idx - 210):idx + 1]
        rsi = self.ta.rsi(c)
        ema50 = self.ta.ema(c, 50)
        ema200 = self.ta.ema(c, 200)
        bb_u, _, bb_l = self.ta.bollinger_bands(c)
        atr = self.ta.atr(h, l, c)
        price = closes[idx]
        sl_d = atr * 1.5
        tp_d = atr * 3.0
        if rsi < 35 and price < bb_l and ema50 > ema200:
            return {"action": "BUY", "entry": price, "sl": price - sl_d,
                    "tp1": price + tp_d * 0.6, "tp2": price + tp_d, "leverage": self.leverage}
        if rsi > 65 and price > bb_u and ema50 < ema200:
            return {"action": "SELL", "entry": price, "sl": price + sl_d,
                    "tp1": price - tp_d * 0.6, "tp2": price - tp_d, "leverage": self.leverage}
        return {"action": "HOLD"}


class Backtester:
    def __init__(self, initial_balance: float = 10000.0, commission_pct: float = 0.05):
        self.initial_balance = initial_balance
        self.commission_pct = commission_pct

    def run(self, symbol: str, ohlcv: list, leverage: int = 3) -> BacktestResult:
        log.info(f"📈 Бэктест {symbol} | {len(ohlcv)} свечей | {leverage}x")
        opens = [c[1] for c in ohlcv]
        highs = [c[2] for c in ohlcv]
        lows = [c[3] for c in ohlcv]
        closes = [c[4] for c in ohlcv]

        strategy = SimpleRuleStrategy(leverage=leverage)
        balance = self.initial_balance
        trades: list = []
        position = None

        for i in range(len(closes)):
            price = closes[i]
            if position:
                side = position["side"]
                entry = position["entry"]
                sl = position["sl"]
                tp2 = position["tp2"]
                lev = position["leverage"]
                sz = position["size_usd"]
                hit_sl = (side == "long" and lows[i] <= sl) or (side == "short" and highs[i] >= sl)
                hit_tp = (side == "long" and highs[i] >= tp2) or (side == "short" and lows[i] <= tp2)
                if hit_sl or hit_tp:
                    ep = sl if hit_sl else tp2
                    if side == "long":
                        pnl_pct = (ep - entry) / entry * 100 * lev
                    else:
                        pnl_pct = (entry - ep) / entry * 100 * lev
                    pnl_usd = sz * pnl_pct / 100 / lev
                    commission = sz * self.commission_pct / 100
                    balance += pnl_usd - commission
                    trades.append(BacktestTrade(symbol, side, entry, ep, lev, position["idx"],
                                                 i, pnl_pct, pnl_usd, "sl" if hit_sl else "tp2"))
                    position = None

            if not position:
                sig = strategy.signal(closes, highs, lows, i)
                if sig["action"] in ("BUY", "SELL"):
                    sz = balance * 0.05 * sig["leverage"]
                    commission = sz * self.commission_pct / 100
                    balance -= commission
                    position = {
                        "side": "long" if sig["action"] == "BUY" else "short",
                        "entry": sig["entry"], "sl": sig["sl"],
                        "tp1": sig["tp1"], "tp2": sig["tp2"],
                        "leverage": sig["leverage"], "size_usd": sz, "idx": i
                    }

        if position:
            price = closes[-1]
            side = position["side"]
            entry = position["entry"]
            lev = position["leverage"]
            sz = position["size_usd"]
            pnl_pct = ((price - entry) / entry if side == "long" else (entry - price) / entry) * 100 * lev
            pnl_usd = sz * pnl_pct / 100 / lev
            balance += pnl_usd
            trades.append(BacktestTrade(symbol, side, entry, price, lev,
                                         position["idx"], len(closes) - 1, pnl_pct, pnl_usd, "end"))

        wins = [t for t in trades if t.pnl_usd > 0]
        losses = [t for t in trades if t.pnl_usd <= 0]
        total_pnl_usd = sum(t.pnl_usd for t in trades)
        total_pnl_pct = (balance - self.initial_balance) / self.initial_balance * 100
        peak = self.initial_balance
        max_dd = 0.0
        running = self.initial_balance
        for t in trades:
            running += t.pnl_usd
            if running > peak:
                peak = running
            dd = (peak - running) / peak * 100
            if dd > max_dd:
                max_dd = dd

        if len(trades) > 1:
            rets = [t.pnl_pct for t in trades]
            avg_r = sum(rets) / len(rets)
            std_r = (sum((r - avg_r) ** 2 for r in rets) / len(rets)) ** 0.5
            sharpe = (avg_r / std_r * (252 ** 0.5)) if std_r > 0 else 0.0
        else:
            sharpe = 0.0

        gp = sum(t.pnl_usd for t in wins) if wins else 0.0
        gl = abs(sum(t.pnl_usd for t in losses)) if losses else 1e-9

        result = BacktestResult(
            symbol=symbol, total_trades=len(trades),
            win_trades=len(wins), loss_trades=len(losses),
            win_rate=round(len(wins) / len(trades) * 100 if trades else 0, 1),
            total_pnl_pct=round(total_pnl_pct, 2), total_pnl_usd=round(total_pnl_usd, 2),
            max_drawdown_pct=round(max_dd, 2), sharpe_ratio=round(sharpe, 2),
            profit_factor=round(gp / gl, 2),
            avg_win_pct=round(sum(t.pnl_pct for t in wins) / len(wins), 2) if wins else 0.0,
            avg_loss_pct=round(sum(t.pnl_pct for t in losses) / len(losses), 2) if losses else 0.0,
            best_trade_pct=round(max((t.pnl_pct for t in trades), default=0), 2),
            worst_trade_pct=round(min((t.pnl_pct for t in trades), default=0), 2),
            trades=trades,
        )
        self._print_report(result)
        return result

    def _print_report(self, r: BacktestResult):
        print(f"""
╔══════════════════════════════════════╗
║       РЕЗУЛЬТАТЫ БЭКТЕСТА           ║
╠══════════════════════════════════════╣
║ Символ:          {r.symbol:<20} ║
║ Всего сделок:    {r.total_trades:<20} ║
║ Побед / Потерь:  {r.win_trades}/{r.loss_trades:<18} ║
║ Win Rate:        {r.win_rate:<19.1f}% ║
║ Итого P&L:       {r.total_pnl_pct:<18.2f}% ║
║ Итого P&L USD:   ${r.total_pnl_usd:<19.2f} ║
║ Макс. просадка:  {r.max_drawdown_pct:<19.2f}% ║
║ Sharpe Ratio:    {r.sharpe_ratio:<20.2f} ║
║ Profit Factor:   {r.profit_factor:<20.2f} ║
║ Средний выигрыш: {r.avg_win_pct:<19.2f}% ║
║ Средний проигрыш:{r.avg_loss_pct:<19.2f}% ║
╚══════════════════════════════════════╝""")


def create_exchange() -> ccxt.Exchange:
    exchange_id = os.getenv("EXCHANGE", "binance")
    exchange_class = getattr(ccxt, exchange_id)
    exchange = exchange_class({
        "apiKey": os.getenv("EXCHANGE_API_KEY", ""),
        "secret": os.getenv("EXCHANGE_SECRET", ""),
        "enableRateLimit": True,
        "options": {"defaultType": "future"},
    })
    if os.getenv("USE_TESTNET", "true").lower() == "true":
        exchange.set_sandbox_mode(True)
        log.info("🧪 Testnet активирован")
    return exchange


def run_agent():
    EXCHANGE_ID = os.getenv("EXCHANGE", "binance")
    DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"
    SYMBOLS = os.getenv("SYMBOLS", "BTC/USDT,ETH/USDT").split(",")
    LOOP_INTERVAL = int(os.getenv("LOOP_INTERVAL_SEC", "3600"))

    print(f"""
╔══════════════════════════════════════════════════════════╗
║         🤖 CRYPTO FUTURES AI AGENT v1.0                 ║
╠══════════════════════════════════════════════════════════╣
║  Режим:    {'СИМУЛЯЦИЯ (DRY RUN)' if DRY_RUN else '⚠️  РЕАЛЬНАЯ ТОРГОВЛЯ    '}          ║
║  Биржа:    {EXCHANGE_ID.upper():<48} ║
║  Символы:  {',  '.join(SYMBOLS):<48} ║
║  Интервал: {str(LOOP_INTERVAL)+'с':<48} ║
╚══════════════════════════════════════════════════════════╝""")

    notify(
        f"🤖 <b>AI Агент запущен</b>\n"
        f"Биржа: {EXCHANGE_ID} | Режим: {'СИМУЛЯЦИЯ' if DRY_RUN else '⚠️ РЕАЛЬНАЯ'}\n"
        f"Символы: {', '.join(SYMBOLS)}"
    )

    exchange = create_exchange()
    fetcher = DataFetcher(exchange)
    agent = ClaudeAgent()
    risk = RiskManager(RiskConfig())
    executor = OrderExecutor(exchange, dry_run=DRY_RUN)
    iteration = 0

    while True:
        iteration += 1
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        log.info(f"\n{'─' * 50}\n  Итерация #{iteration} | {ts}\n{'─' * 50}")

        balance = executor.get_balance()
        log.info(f"💰 Баланс: ${balance:,.2f}")

        for symbol in SYMBOLS:
            try:
                snapshot = fetcher.fetch(symbol)
                executor.update_pnl(symbol, snapshot.price)
                current_pos = executor.open_positions.get(symbol)
                signal = agent.analyze(snapshot, current_pos)
                allowed, reason = risk.validate_signal(
                    signal, balance,
                    list(executor.open_positions.values()),
                    snapshot.spread_pct, snapshot.funding_rate,
                )
                if not allowed:
                    log.warning(f"🚫 Заблокировано: {reason}")
                    continue
                position_usd = risk.calculate_position_size(balance, signal)
                result = executor.execute(symbol, signal, position_usd)
                if result and signal.action != "HOLD":
                    emoji = "🟢" if signal.action == "BUY" else "🔴"
                    notify(
                        f"{emoji} <b>{signal.action} {symbol}</b>\n"
                        f"Цена: ${snapshot.price:,.2f}\n"
                        f"SL: ${signal.stop_loss:,.2f} | TP1: ${signal.take_profit_1:,.2f}\n"
                        f"Плечо: {signal.leverage}x | R:R {signal.risk_reward:.1f}\n"
                        f"Уверенность: {signal.confidence:.0%}\n"
                        f"💬 {signal.reasoning}"
                    )
                time.sleep(2)
            except Exception as e:
                log.error(f"❌ Ошибка {symbol}: {e}", exc_info=True)
                notify(f"⚠️ Ошибка агента {symbol}: {e}")

        log.info(f"\n⏳ Следующая проверка через {LOOP_INTERVAL}с...")
        time.sleep(LOOP_INTERVAL)


def run_backtest():
    SYMBOLS = os.getenv("SYMBOLS", "BTC/USDT,ETH/USDT").split(",")
    LEVERAGE = int(os.getenv("BACKTEST_LEVERAGE", "3"))
    LIMIT = int(os.getenv("BACKTEST_CANDLES", "2000"))
    print(f"\n📈 Запуск бэктеста | Символы: {SYMBOLS} | Плечо: {LEVERAGE}x | Свечей: {LIMIT}")

    exchange = ccxt.binance({"options": {"defaultType": "future"}})
    bt = Backtester(initial_balance=10000.0)

    for symbol in SYMBOLS:
        log.info(f"Загружаю данные {symbol}...")
        ohlcv = exchange.fetch_ohlcv(symbol, "1h", limit=LIMIT)
        bt.run(symbol, ohlcv, leverage=LEVERAGE)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "agent"
    if mode == "backtest":
        run_backtest()
    else:
        run_agent()
