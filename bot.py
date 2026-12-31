import os
import re
from datetime import datetime, timedelta
from threading import Thread
from flask import Flask
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# --- Flask server (Render ko 24/7 awake rakhne ke liye) ---
app = Flask(__name__)

@app.route('/')
def home():
    return "CCM Report Bot is running!"

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# --- 5-minute floor rounding helper (10:43 -> 10:40) ---
def round_time_5min(time_str):
    t = datetime.strptime(time_str.strip(), "%H:%M")
    rounded_minute = (t.minute // 5) * 5
    return t.replace(minute=rounded_minute, second=0)

def calc_duration(start_dt, end_dt):
    if end_dt < start_dt:
        end_dt += timedelta(days=1)
    diff = end_dt - start_dt
    total_mins = int(diff.total_seconds() // 60)
    hrs, mins = divmod(total_mins, 60)
    return f"{hrs}:{mins:02d}"

# --- Bot Commands ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "CCM Heat & Billet Report Bot ready hai!\n\n"
        "Report banane ke liye niche diye format mein message bhejein:\n\n"
        "SEQ: 4\n"
        "SIZE: 125\n"
        "HEAT: A5, 7:50, 11:15, 19620, 8670\n"
        "HEAT: D5, 8:40, 11:58, 16330, 8860\n"
        "MILL1: 83 x 225\n"
        "MILL2: 97 x 3\n"
        "SHORT: 6m x 1, 4m x 1, 3m x 1\n\n"
        "Rules:\n"
        "- SIZE: 125 (factor 3) ya 160 (factor 4.9)\n"
        "- Time apne aap 5-min round ho jayega (10:43 -> 10:40)\n"
        "- MILL1, MILL2, SHORT aap har baar alag entry kar sakte hain."
    )
    await update.message.reply_text(help_text)

async def handle_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    if "HEAT:" not in text.upper() and "MILL1:" not in text.upper():
        return

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    seq_no = "N/A"
    size = 125
    factor = 3.0
    heats = []
    billet_lines = []
    total_billet_wt = 0.0

    for line in lines:
        upper = line.upper()
        if upper.startswith("SEQ:"):
            seq_no = line.split(":", 1)[1].strip()
        elif upper.startswith("SIZE:"):
            val = re.findall(r'\d+', line.split(":", 1)[1])
            if val and val[0] == "160":
                size = 160
                factor = 4.9
            else:
                size = 125
                factor = 3.0
        elif upper.startswith("HEAT:"):
            parts = [p.strip() for p in line.split(":", 1)[1].split(",")]
            if len(parts) >= 5:
                name, st_raw, en_raw = parts[0], parts[1], parts[2]
                full_wt, empty_wt = int(parts[3]), int(parts[4])
                st_dt = round_time_5min(st_raw)
                en_dt = round_time_5min(en_raw)
                dur = calc_duration(st_dt, en_dt)
                net_wt = full_wt - empty_wt
                heats.append((name, st_dt.strftime("%H:%M"), en_dt.strftime("%H:%M"), dur, full_wt, empty_wt, net_wt))
        elif upper.startswith("MILL1:") or upper.startswith("MILL2:"):
            label = line.split(":", 1)[0].strip()
            nums = re.findall(r'\d+\.?\d*', line.split(":", 1)[1])
            if len(nums) >= 2:
                length, count = float(nums[0]), int(nums[1])
                wt = length * count * factor
                total_billet_wt += wt
                billet_lines.append(f"{label}: {length:g} x {count} = {wt:,.0f} kg")
        elif upper.startswith("SHORT:"):
            items = [i.strip() for i in line.split(":", 1)[1].split(",")]
            for item in items:
                nums = re.findall(r'\d+\.?\d*', item)
                if len(nums) >= 2:
                    m_len, count = float(nums[0]), int(nums[1])
                    # 1 meter = 39.37 inches approx; copy standard: 6m=720kg, 4m=480kg, 3m=360kg for 125x125
                    wt_per_m = 120 if size == 125 else 196
                    wt = m_len * count * wt_per_m
                    total_billet_wt += wt
                    billet_lines.append(f"{m_len:g}m x {count} = {wt:,.0f} kg")

    # Output format
    out = [f"Sequence {seq_no} Report ({size}x{size})"]
    if heats:
        out.append("\nHeat Details:")
        total_net = 0
        for h in heats:
            name, st, en, dur, full_w, emp_w, net_w = h
            total_net += net_w
            out.append(f"{name}: {st}-{en} ({dur}) | {full_w}-{emp_w} = {net_w:,} kg")
        out.append(f"Total Ladle Net: {total_net:,} kg ({total_net/1000:.3f} MT)")

    if billet_lines:
        out.append("\nBillet Counting:")
        out.extend(billet_lines)
        out.append(f"Total Billet Wt: {total_billet_wt:,.0f} kg")

    if len(out) > 1:
        await update.message.reply_text("\n".join(out))

def main():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise ValueError("BOT_TOKEN environment variable missing!")
    Thread(target=run_flask, daemon=True).start()
    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_report))
    application.run_polling()

if __name__ == "__main__":
    main()
