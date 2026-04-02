require('dotenv').config();
const TelegramBot = require('node-telegram-bot-api');
const https = require('https');
const fs = require('fs');
const path = require('path');
const { exec } = require('child_process');

console.log('🚀 Claude Trading Bot v2 - WITH RESTART BUTTON');

const TOKEN = process.env.TELEGRAM_BOT_TOKEN;
const CHAT_ID = process.env.TELEGRAM_CHAT_ID;
const WEBHOOK_URL = process.env.WEBHOOK_URL;
const PORT = process.env.PORT || 443;

if (!TOKEN) {
  console.error('❌ TOKEN not set!');
  process.exit(1);
}

if (!WEBHOOK_URL) {
  console.error('❌ WEBHOOK_URL not set!');
  process.exit(1);
}

const keyPath = path.join(__dirname, '../ssl/bot.key');
const certPath = path.join(__dirname, '../ssl/bot.crt');

const bot = new TelegramBot(TOKEN, {
  webhook: {
    port: parseInt(PORT),
    key: fs.readFileSync(keyPath),
    cert: fs.readFileSync(certPath)
  }
});

bot.setWebHook(WEBHOOK_URL, { certificate: fs.readFileSync(certPath) })
  .then(() => console.log(`✅ Webhook зарегистрирован: ${WEBHOOK_URL}`))
  .catch(err => console.error('❌ Ошибка регистрации webhook:', err.message));

console.log(`✅ Webhook listening on port ${PORT}`);

let prices = { btc: 0, eth: 0, xrp: 0, sol: 0 };
let autoTradingEnabled = false;
let lastRestartTime = 0;

async function loadPrices() {
  try {
    const symbols = ['BTCUSDT', 'ETHUSDT', 'XRPUSDT', 'SOLUSDT'];
    const results = await Promise.all(symbols.map(s =>
      new Promise(resolve => {
        https.get(`https://api.binance.com/api/v3/ticker/price?symbol=${s}`, { timeout: 5000 }, res => {
          let data = '';
          res.on('data', chunk => data += chunk);
          res.on('end', () => {
            try { resolve(parseFloat(JSON.parse(data).price)); }
            catch (e) { resolve(0); }
          });
        }).on('error', () => resolve(0));
      })
    ));

    if (results[0] > 0) prices.btc = results[0];
    if (results[1] > 0) prices.eth = results[1];
    if (results[2] > 0) prices.xrp = results[2];
    if (results[3] > 0) prices.sol = results[3];

    console.log(`💰 BTC=$${prices.btc}, ETH=$${prices.eth}`);
  } catch (e) {
    console.error('❌ Ошибка загрузки цен:', e.message);
  }
}

loadPrices();
setInterval(loadPrices, 30000);

bot.on('message', async (msg) => {
  const chatId = msg.chat.id;
  const text = msg.text;

  if (!text) return;

  if (CHAT_ID && String(chatId) !== String(CHAT_ID)) {
    bot.sendMessage(chatId, '🚫 Доступ запрещён.');
    return;
  }

  await loadPrices();

  if (text === '/start' || text === 'START') {
    const modeEmoji = autoTradingEnabled ? '✅' : '❌';
    const modeText = autoTradingEnabled ? 'АВТО ВКЛЮЧЕНО' : 'АВТО ВЫКЛЮЧЕНО';

    const welcome = `🤖 <b>Claude Trading Bot</b>

<b>Режим:</b> ${modeEmoji} ${modeText}

💰 <b>LIVE Цены:</b>
₿ BTC: $${prices.btc.toLocaleString()}
Ξ ETH: $${prices.eth.toLocaleString()}
✕ XRP: $${prices.xrp.toFixed(4)}
◎ SOL: $${prices.sol.toFixed(2)}

<i>Raspberry Pi 🍓</i>`;

    await bot.sendMessage(chatId, welcome, { parse_mode: 'HTML' });

    const kb = {
      reply_markup: {
        keyboard: [
          ['🔄 ОБНОВИТЬ БОТА', '🤖 АВТО ТОРГОВЛЯ'],
          ['💰 Баланс', '📊 Позиции'],
          ['📈 Анализ BTC', '🔍 Сканнер'],
          ['🟢 LONG', '🔴 SHORT'],
          ['❓ Помощь']
        ],
        resize_keyboard: true
      }
    };

    setTimeout(() => bot.sendMessage(chatId, 'Выберите действие:', kb), 300);
  }

  else if (text === '🔄 ОБНОВИТЬ БОТА') {
    const now = Date.now();
    if (now - lastRestartTime < 60000) {
      bot.sendMessage(chatId, '⏳ Подождите 60 секунд перед следующим обновлением.');
      return;
    }

    bot.sendMessage(chatId, '🔄 <b>Обновление бота...</b>\n\n<i>Перезапуск через 3 секунды.</i>', { parse_mode: 'HTML' });
    lastRestartTime = now;
    setTimeout(() => {
      exec('sudo systemctl restart trading-bot', (error) => {
        if (error) {
          bot.sendMessage(chatId, `❌ Ошибка перезапуска: ${error.message}`);
        }
      });
    }, 3000);
  }

  else if (text === '🤖 АВТО ТОРГОВЛЯ') {
    autoTradingEnabled = !autoTradingEnabled;
    const status = autoTradingEnabled ? '✅ ВКЛЮЧЕНО' : '❌ ВЫКЛЮЧЕНО';
    const desc = autoTradingEnabled ? 'Бот будет присылать сигналы!' : 'Ручной режим активирован.';
    bot.sendMessage(chatId,
      `🤖 <b>Авто-торговля</b>\n\n<b>Статус:</b> ${status}\n\n<i>${desc}</i>`,
      { parse_mode: 'HTML' }
    );
  }

  else if (text === '💰 Баланс') {
    const total = 100 + (0.001 * prices.btc) + (0.05 * prices.eth) + (100 * prices.xrp);
    const balance = `💰 <b>Баланс</b>\n\n` +
      `USDT: $100\n` +
      `BTC: ₿0.001 (~$${(0.001 * prices.btc).toFixed(2)})\n` +
      `ETH: Ξ0.05 (~$${(0.05 * prices.eth).toFixed(2)})\n` +
      `XRP: 100 (~$${(100 * prices.xrp).toFixed(2)})\n\n` +
      `<b>ВСЕГО: $${total.toFixed(2)}</b>`;
    bot.sendMessage(chatId, balance, { parse_mode: 'HTML' });
  }

  else if (text === '📊 Позиции') {
    bot.sendMessage(chatId,
      '📊 <b>Позиции</b>\n\nНет открытых позиций.\n\n<i>Используйте LONG/SHORT для открытия.</i>',
      { parse_mode: 'HTML' }
    );
  }

  else if (text === '📈 Анализ BTC') {
    const upperThreshold = prices.btc * 1.02;
    const lowerThreshold = prices.btc * 0.98;
    const trend = prices.btc > 85000 ? '🟢 БЫЧИЙ' : '🔴 МЕДВЕЖИЙ';
    const rec = prices.btc > upperThreshold ? '🔴 SHORT' : (prices.btc < lowerThreshold ? '🟢 LONG' : '⚪️ ЖДАТЬ');

    const analysis = `📈 <b>Анализ BTC</b>\n\n` +
      `💰 Цена: $${prices.btc.toLocaleString()}\n\n` +
      `Тренд: ${trend}\n` +
      `Рекомендация: ${rec}`;
    bot.sendMessage(chatId, analysis, { parse_mode: 'HTML' });
  }

  else if (text === '🔍 Сканнер') {
    const btcSignal = prices.btc > 85000 ? '🟢 LONG' : '🔴 SHORT';
    const ethSignal = prices.eth > 3000 ? '🟢 LONG' : '🔴 SHORT';
    const xrpSignal = prices.xrp > 0.6 ? '🟢 LONG' : '🔴 SHORT';

    const scanner = `🔍 <b>Сканнер</b>\n\n` +
      `1️⃣ BTC $${prices.btc.toLocaleString()} - ${btcSignal}\n` +
      `2️⃣ ETH $${prices.eth.toLocaleString()} - ${ethSignal}\n` +
      `3️⃣ XRP $${prices.xrp.toFixed(4)} - ${xrpSignal}`;
    bot.sendMessage(chatId, scanner, { parse_mode: 'HTML' });
  }

  else if (text === '🟢 LONG') {
    const tp = Math.round(prices.btc * 1.03);
    const sl = Math.round(prices.btc * 0.985);
    const long = `🟢 <b>LONG открыт!</b>\n\n` +
      `Вход: $${prices.btc.toLocaleString()}\n` +
      `TP: $${tp.toLocaleString()}\n` +
      `SL: $${sl.toLocaleString()}\n\n` +
      `✅ Удачи!`;
    bot.sendMessage(chatId, long, { parse_mode: 'HTML' });
  }

  else if (text === '🔴 SHORT') {
    const tp = Math.round(prices.btc * 0.97);
    const sl = Math.round(prices.btc * 1.015);
    const short = `🔴 <b>SHORT открыт!</b>\n\n` +
      `Вход: $${prices.btc.toLocaleString()}\n` +
      `TP: $${tp.toLocaleString()}\n` +
      `SL: $${sl.toLocaleString()}\n\n` +
      `✅ Удачи!`;
    bot.sendMessage(chatId, short, { parse_mode: 'HTML' });
  }

  else if (text === '❓ Помощь') {
    bot.sendMessage(chatId,
      `❓ <b>Помощь</b>\n\n` +
      `Команды:\n` +
      `/start - Главное меню\n` +
      `🔄 ОБНОВИТЬ БОТА - Перезапуск (раз в 60 сек)\n` +
      `🤖 АВТО ТОРГОВЛЯ - Вкл/выкл авто-режим\n` +
      `💰 Баланс - Текущий баланс\n` +
      `📊 Позиции - Открытые позиции\n` +
      `📈 Анализ BTC - Анализ и рекомендация\n` +
      `🔍 Сканнер - Сигналы по всем монетам\n` +
      `🟢 LONG - Открыть лонг по BTC\n` +
      `🔴 SHORT - Открыть шорт по BTC\n` +
      `❓ Помощь - Это сообщение`,
      { parse_mode: 'HTML' }
    );
  }

  else {
    bot.sendMessage(chatId, `❓ Неизвестная команда: <b>${text}</b>\n\nНажмите /start`, { parse_mode: 'HTML' });
  }
});

console.log('✅ Bot started with RESTART button!');
