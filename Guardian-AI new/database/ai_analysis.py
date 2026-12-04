
import json
import ollama

MODEL = "llama3.2:3b"


def build_safety_actions(observations):
    """Generate safety instructions from recorded observations."""

    observations = observations or {}

    responsiveness = str(
        observations.get("responsiveness", "Not yet assessed")
    ).strip().lower()

    breathing = str(
        observations.get("breathing", "Not yet assessed")
    ).strip().lower()

    critical_responses = {
        "unresponsive",
        "not responsive",
        "unconscious",
    }

    abnormal_breathing = {
        "not breathing normally",
        "abnormal",
        "only gasping",
        "not breathing",
    }

    if (
        responsiveness in critical_responses
        and breathing in abnormal_breathing
    ):
        return (
            "4. SAFETY ACTIONS\n"
            "• Call emergency services immediately.\n"
            "• Start CPR according to your training and "
            "dispatcher instructions; use an AED as soon "
            "as available.\n"
            "• Do not delay care for AI analysis or hospital search."
        )

    return (
        "4. SAFETY ACTIONS\n"
        "• Current responsiveness and breathing must be "
        "checked immediately if not already assessed.\n"
        "• If the worker is unresponsive and not breathing "
        "normally or is only gasping, call emergency services "
        "immediately and follow CPR/AED instructions.\n"
        "• Do not give food, water, or medication to an "
        "unconscious person.\n"
        "• Do not assume emergency care is unnecessary based "
        "on historical records or missing observations."
    )


def analyze_employee_history(
    medical_records,
    incident_records,
    current_observations=None,
):
    """Summarize history locally and append rule-based safety actions."""

    observations = current_observations or {}

    data = {
        "medical_history": medical_records or [],
        "previous_incidents": incident_records or [],
    }

    instructions = """
You are Guardian-AI, an industrial incident support assistant.

Summarize the supplied information in exactly three sections:

1. DOCUMENTED MEDICAL HISTORY
2. PREVIOUS INCIDENTS
3. INFORMATION TO VERIFY

Rules:
- Use only the supplied records.
- Never invent diagnoses, symptoms, medicines, allergies, or vital signs.
- Report a disease only when explicitly documented.
- Distinguish historical information from current condition.
- Say "Not documented" when information is missing.
- Do not recommend medication, food, or water.
- Do not generate a SAFETY ACTIONS section.
- Do not state that emergency care is unnecessary.
- Keep the summary concise, under 120 words.
"""

    try:
        response = ollama.chat(
            model=MODEL,
            messages=[
                {
                    "role": "system",
                    "content": instructions,
                },
                {
                    "role": "user",
                    "content": json.dumps(data, default=str),
                },
            ],
            options={"temperature": 0},
        )

        summary = response["message"]["content"].strip()

        if not summary:
            summary = (
                "Historical summary unavailable. "
                "Review the source records manually."
            )

    except Exception:
        summary = (
            "Historical summary unavailable. "
            "Review the source records manually."
        )

    safety_actions = build_safety_actions(observations)

    return summary + "\n\n" + safety_actions
