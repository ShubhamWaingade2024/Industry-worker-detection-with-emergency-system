
import os
import sqlite3
import logging
import asyncio
import uuid
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

from database.ai_analysis import analyze_employee_history


# ==================================================
# 1. CONFIGURATION
# ==================================================

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "database" / "guardian_import_tmp.db"

load_dotenv(ROOT / ".env")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
PLANT = os.getenv("PLANT_NAME", "Guardian-AI Plant")
COMPANY = os.getenv("COMPANY_NAME", "Guardian-AI")

# Your supplied plant coordinates
PLANT_LAT = float(os.getenv("PLANT_LATITUDE", "18.623119"))
PLANT_LON = float(os.getenv("PLANT_LONGITUDE", "73.815865"))

ALLOWED_IDS = {
    int(value.strip())
    for value in os.getenv(
        "TELEGRAM_ALLOWED_USER_IDS", ""
    ).split(",")
    if value.strip().isdigit()
}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Prototype storage. Incidents are lost if the bot restarts.
ACTIVE_INCIDENTS = {}
TIMER_TASKS = {}


# ==================================================
# 2. DATABASE AND HOSPITAL SEARCH
# ==================================================

def db_connect():
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    return sqlite3.connect(DB_PATH, timeout=10)


def is_authorized(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id in ALLOWED_IDS)


def hospital_search_url():
    """Open Google Maps hospital results around the plant."""
    query = urlencode({
        "api": "1",
        "query": f"hospitals near {PLANT_LAT},{PLANT_LON}",
    })
    return f"https://www.google.com/maps/search/?{query}"


# ==================================================
# 3. TELEGRAM BUTTONS
# ==================================================

def employee_keyboard(incident_id, employees):
    keyboard = []

    for employee_id, employee_name in employees:
        keyboard.append([
            InlineKeyboardButton(
                f"{employee_id} — {employee_name}",
                callback_data=f"select:{employee_id}:{incident_id}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            "🚨 EMERGENCY NOW",
            callback_data=f"emergency:{incident_id}",
        )
    ])

    return InlineKeyboardMarkup(keyboard)


def incident_keyboard(incident_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🚨 EMERGENCY NOW",
                callback_data=f"emergency:{incident_id}",
            )
        ],
        [
            InlineKeyboardButton(
                "Responsive / breathing normally",
                callback_data=f"status:ok:{incident_id}",
            )
        ],
        [
            InlineKeyboardButton(
                "Unresponsive / not breathing normally",
                callback_data=f"status:critical:{incident_id}",
            )
        ],
    ])


# ==================================================
# 4. EMERGENCY RESPONSE
# ==================================================

async def send_emergency_options(message, incident_id):
    incident = ACTIVE_INCIDENTS.get(incident_id, {})

    text = (
        "🚨 GUARDIAN-AI — EMERGENCY RESPONSE\n\n"
        f"Incident: {incident_id}\n"
        f"Plant: {PLANT}\n"
        f"Camera: {incident.get('camera_id', 'Not recorded')}\n"
        f"Line: {incident.get('line', 'Not recorded')}\n"
        f"Employee: {incident.get('employee_id', 'Not selected')}\n\n"
        "IMMEDIATE ACTIONS\n"
        "• Contact emergency services immediately when needed. "
        "In India, call 112.\n"
        "• Check responsiveness and normal breathing if safe.\n"
        "• If unresponsive and not breathing normally, or only "
        "gasping, start CPR according to training and dispatcher "
        "instructions. Use an AED as soon as available.\n"
        "• Do not give food, water, or medication to an unconscious "
        "person.\n"
        "• Do not wait for AI, employee selection, or the timer.\n\n"
        "NEARBY HOSPITALS\n"
        f"{hospital_search_url()}\n\n"
        "Hospital results and availability must be verified. "
        "Do not delay emergency-service contact to search."
    )

    await message.reply_text(
        text,
        reply_markup=incident_keyboard(incident_id),
        disable_web_page_preview=True,
    )


async def activate_emergency(
    message,
    incident_id,
    responder_id,
):
    incident = ACTIVE_INCIDENTS.get(incident_id)

    if incident:
        incident["status"] = "emergency"
        incident["emergency_pressed_by"] = responder_id

    task = TIMER_TASKS.get(incident_id)
    if task and not task.done():
        task.cancel()

    await send_emergency_options(message, incident_id)

    logger.warning(
        "Emergency activated: incident=%s responder=%s",
        incident_id,
        responder_id,
    )


# ==================================================
# 5. ONE-MINUTE FOLLOW-UP
# ==================================================

async def follow_up_timer(app, incident_id):
    try:
        await asyncio.sleep(60)

        incident = ACTIVE_INCIDENTS.get(incident_id)

        # Do not send the timer reminder if the incident was
        # already escalated or a responder confirmed normal status.
        if not incident or incident["status"] != "pending":
            return

        incident["status"] = "follow_up_due"

        text = (
            "⏱️ GUARDIAN-AI — ONE-MINUTE FOLLOW-UP\n\n"
            f"Incident: {incident_id}\n"
            "No responder status was recorded.\n\n"
            "Check the worker immediately. If unresponsive and "
            "not breathing normally or only gasping, contact "
            "emergency services and follow CPR/AED instructions.\n\n"
            "Nearby hospital search:\n"
            f"{hospital_search_url()}\n\n"
            "Do not wait longer if emergency care is needed."
        )

        for user_id in ALLOWED_IDS:
            try:
                await app.bot.send_message(
                    chat_id=user_id,
                    text=text,
                    reply_markup=incident_keyboard(incident_id),
                    disable_web_page_preview=True,
                )
            except Exception:
                logger.exception(
                    "Follow-up message failed for user %s",
                    user_id,
                )

    except asyncio.CancelledError:
        pass


# ==================================================
# 6. CREATE A FALL INCIDENT
# ==================================================

async def create_fall_incident(
    app,
    camera_id="Not recorded",
    line_name="Not recorded",
    image_path=None,
    test_mode=False,
):
    incident_id = uuid.uuid4().hex[:8]

    ACTIVE_INCIDENTS[incident_id] = {
        "status": "pending",
        "employee_id": None,
        "camera_id": camera_id,
        "line": line_name,
        "test_mode": test_mode,
    }

    try:
        with db_connect() as conn:
            employees = conn.execute(
                """
                SELECT employee_id, employee_name
                FROM employees
                ORDER BY employee_id
                """
            ).fetchall()

    except sqlite3.Error:
        logger.exception("Unable to load employees")
        ACTIVE_INCIDENTS[incident_id]["status"] = "database_error"

        for user_id in ALLOWED_IDS:
            try:
                await app.bot.send_message(
                    chat_id=user_id,
                    text=(
                        "Fall alert workflow could not load employee "
                        "records. Follow workplace emergency procedures "
                        "and contact emergency services when needed."
                    ),
                )
            except Exception:
                logger.exception("Could not send database error alert")

        return incident_id

    caption = (
        "🟠 TEST FALL ALERT" if test_mode
        else "🚨 POSSIBLE FALL DETECTED"
    )

    caption += (
        f"\nIncident: {incident_id}"
        f"\nCompany: {COMPANY}"
        f"\nPlant: {PLANT}"
        f"\nCamera: {camera_id}"
        f"\nLine: {line_name}"
        "\n\nSelect the correct employee or press "
        "EMERGENCY NOW. Confirm the worker's current condition."
    )

    keyboard = employee_keyboard(incident_id, employees)

    # Send the alert and one camera snapshot to each authorized user.
    for user_id in ALLOWED_IDS:
        try:
            if image_path and Path(image_path).is_file():
                with open(image_path, "rb") as photo:
                    await app.bot.send_photo(
                        chat_id=user_id,
                        photo=photo,
                        caption=caption,
                        reply_markup=keyboard,
                    )
            else:
                await app.bot.send_message(
                    chat_id=user_id,
                    text=caption + "\nCamera image unavailable.",
                    reply_markup=keyboard,
                )

        except Exception:
            logger.exception(
                "Could not send fall alert to user %s",
                user_id,
            )

    TIMER_TASKS[incident_id] = asyncio.create_task(
        follow_up_timer(app, incident_id)
    )

    logger.warning(
        "Fall incident created: id=%s camera=%s line=%s",
        incident_id,
        camera_id,
        line_name,
    )

    return incident_id


# ==================================================
# 7. TELEGRAM COMMANDS
# ==================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Guardian-AI is running.\n\n"
        "/myid - Show your Telegram ID\n"
        "/employees - Browse employee records\n"
        "/falltest - Test the fall workflow\n\n"
        "The test command does not connect to live YOLO."
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        f"Your Telegram user ID is: {update.effective_user.id}"
    )


async def employees(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        await update.effective_message.reply_text("Access restricted.")
        return

    try:
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT employee_id, employee_name
                FROM employees
                ORDER BY employee_id
                """
            ).fetchall()

    except sqlite3.Error:
        logger.exception("Employee query failed")
        await update.effective_message.reply_text(
            "Could not access the employee database."
        )
        return

    if not rows:
        await update.effective_message.reply_text(
            "No employees found."
        )
        return

    keyboard = [
        [InlineKeyboardButton(
            f"{employee_id} — {name}",
            callback_data=f"browse:{employee_id}",
        )]
        for employee_id, name in rows
    ]

    await update.effective_message.reply_text(
        "Select an employee to view documented history:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def falltest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        await update.effective_message.reply_text("Access restricted.")
        return

    incident_id = await create_fall_incident(
        app=context.application,
        camera_id="CAM-01 (TEST)",
        line_name="Main Line (TEST)",
        image_path=None,
        test_mode=True,
    )

    await update.effective_message.reply_text(
        f"Test incident created: {incident_id}\n"
        "Check the fall alert message above."
    )


# ==================================================
# 8. EMPLOYEE HISTORY + OLLAMA SUMMARY
# ==================================================

async def send_employee_history(
    message,
    employee_id,
    incident_id=None,
):
    try:
        with db_connect() as conn:
            conn.row_factory = sqlite3.Row

            employee = conn.execute(
                """
                SELECT *
                FROM employees
                WHERE employee_id = ?
                """,
                (employee_id,),
            ).fetchone()

            if employee is None:
                await message.reply_text("Employee not found.")
                return

            history = conn.execute(
                """
                SELECT date, year, month, health_issue,
                       symptoms, severity, treatment, outcome
                FROM medical_history
                WHERE employee_id = ?
                ORDER BY year DESC, rowid DESC
                LIMIT 8
                """,
                (employee_id,),
            ).fetchall()

            incidents = conn.execute(
                """
                SELECT date, year, month, line, incident_type,
                       injury, severity, hospitalization
                FROM incidents
                WHERE employee_id = ?
                ORDER BY year DESC, rowid DESC
                LIMIT 5
                """,
                (employee_id,),
            ).fetchall()

    except sqlite3.Error:
        logger.exception("History lookup failed")
        await message.reply_text(
            "Could not retrieve records. Follow emergency procedures."
        )
        return

    report = (
        f"EMPLOYEE REPORT — {employee['employee_id']}\n"
        f"Name: {employee['employee_name']}\n"
        f"Department: {employee['department']}\n"
        f"Shop floor: {employee['shop_floor']}\n"
        f"Line: {employee['line']}\n"
        f"Camera: {employee['camera_id']}\n\n"
        "DOCUMENTED MEDICAL HISTORY\n"
    )

    if history:
        for row in history:
            report += (
                f"\n• {row['year'] or ''} {row['month'] or ''}"
                f" — {row['health_issue'] or 'Not recorded'}"
                f"\n  Symptoms: {row['symptoms'] or 'Not recorded'}"
                f"\n  Severity: {row['severity'] or 'Not recorded'}"
                f"\n  Treatment: {row['treatment'] or 'Not recorded'}"
                f"\n  Outcome: {row['outcome'] or 'Not recorded'}\n"
            )
    else:
        report += "\nNo medical history records found.\n"

    report += "\nPREVIOUS INCIDENTS\n"

    if incidents:
        for row in incidents:
            report += (
                f"\n• {row['year'] or ''} {row['month'] or ''}"
                f" — {row['incident_type'] or 'Incident'}"
                f"\n  Injury: {row['injury'] or 'Not recorded'}"
                f"\n  Severity: {row['severity'] or 'Not recorded'}"
                f"\n  Hospitalization: "
                f"{row['hospitalization'] or 'Not recorded'}\n"
            )
    else:
        report += "\nNo incident records found.\n"

    report += (
        "\nHistorical information is not a current diagnosis. "
        "Check the worker's present condition."
    )

    await message.reply_text(report[:3500])

    # Store which employee was selected for this incident.
    if incident_id in ACTIVE_INCIDENTS:
        ACTIVE_INCIDENTS[incident_id]["employee_id"] = employee_id

    await message.reply_text(
        "CURRENT SAFETY CHECK\n"
        "• Check responsiveness and normal breathing immediately.\n"
        "• If unresponsive and not breathing normally or only "
        "gasping, contact emergency services and follow CPR/AED "
        "instructions.\n"
        "• Do not give food, water, or medicine to an unconscious "
        "person.\n"
        "• Do not conclude that emergency care is unnecessary "
        "from historical records."
    )

    try:
        summary = await asyncio.to_thread(
            analyze_employee_history,
            [dict(row) for row in history],
            [dict(row) for row in incidents],
            {
                "responsiveness": "Not yet assessed",
                "breathing": "Not yet assessed",
            },
        )

        await message.reply_text("LOCAL AI SUMMARY\n\n" + summary[:3500])

    except Exception:
        logger.exception("Ollama summary failed")
        await message.reply_text(
            "AI summary unavailable. Do not delay emergency care."
        )


# ==================================================
# 9. BUTTON CALLBACKS
# ==================================================

async def callback_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query
    await query.answer()

    if not is_authorized(update):
        await query.message.reply_text("Access restricted.")
        return

    parts = query.data.split(":")

    if parts[0] == "emergency":
        await activate_emergency(
            query.message,
            parts[1],
            update.effective_user.id,
        )
        return

    if parts[0] == "select":
        employee_id, incident_id = parts[1], parts[2]

        if incident_id not in ACTIVE_INCIDENTS:
            await query.message.reply_text(
                "Incident not found. Follow workplace procedures."
            )
            return

        ACTIVE_INCIDENTS[incident_id]["employee_id"] = employee_id

        await query.message.reply_text(
            f"Employee selected: {employee_id}"
        )

        await send_employee_history(
            query.message,
            employee_id,
            incident_id,
        )
        return

    if parts[0] == "browse":
        await send_employee_history(query.message, parts[1])
        return

    if parts[0] == "status":
        status, incident_id = parts[1], parts[2]
        incident = ACTIVE_INCIDENTS.get(incident_id)

        if not incident:
            await query.message.reply_text("Incident not found.")
            return

        if status == "critical":
            await activate_emergency(
                query.message,
                incident_id,
                update.effective_user.id,
            )
            return

        if status == "ok":
            incident["status"] = "responder_reported_ok"

            task = TIMER_TASKS.get(incident_id)
            if task and not task.done():
                task.cancel()

            await query.message.reply_text(
                "Responder reports that the worker is responsive "
                "and breathing normally. Continue monitoring and "
                "follow workplace procedures. If the condition "
                "worsens, press EMERGENCY NOW."
            )
            return


# ==================================================
# 10. START APPLICATION
# ==================================================

def main():
    if not TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN is missing from the root .env"
        )

    if not ALLOWED_IDS:
        logger.warning("No authorized Telegram user IDs configured.")

    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CommandHandler("employees", employees))
    app.add_handler(CommandHandler("falltest", falltest))

    app.add_handler(
        CallbackQueryHandler(
            callback_handler,
            pattern=r"^(emergency|select|browse|status):",
        )
    )

    print("Guardian-AI bot is running with local Ollama.")
    app.run_polling()


if __name__ == "__main__":
    main()
