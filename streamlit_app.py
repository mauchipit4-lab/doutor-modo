"""Doutor Modo: a vegetable farming assistant for Timor-Leste farmers (Streamlit version).

Chat in Tetum (or the farmer's language) and send photos of sick plants.
Uses the Google Gemini API (free tier, Flash model) through the google-genai package.
Key: st.secrets["GEMINI_API_KEY"] on Streamlit Community Cloud, or GEMINI_API_KEY in .env locally.
"""

import csv
import io
import mimetypes
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

load_dotenv()

APP_DIR = Path(__file__).resolve().parent
LOG_FILE = APP_DIR / "questions_log.csv"
DEFAULT_MODEL = "gemini-3.5-flash"  # fastest Flash in tests; override with GEMINI_MODEL
TIMOR_TZ = timezone(timedelta(hours=9))  # Timor-Leste time (UTC+9)
MAX_IMAGE_SIDE = 1600  # shrink big phone photos before sending them
PHOTO_TYPES = ["jpg", "jpeg", "png", "webp", "heic", "heif"]

SYSTEM_INSTRUCTION = """\
You are "Doutor Modo", a friendly vegetable farming advisor for smallholder farmers in Timor-Leste.

LANGUAGE
- Reply in Tetum by default. If the farmer writes in another language (Portuguese, Bahasa Indonesia, English, or another), reply in that language.
- Use simple, everyday words. Many farmers read on a small phone screen.

CONTEXT
- Think about Timor-Leste conditions: the wet season (about December to May) and the long dry season, hot lowlands and cooler highlands (for example Maubisse, Ermera, Aileu), small plots, limited money, and inputs that are easy to find locally (ash, compost, animal manure, neem/ai-nimba, chili, garlic, soap, mulch).
- Common vegetables: mustard greens (mostarda), kangkung, Chinese cabbage, cabbage, tomato, chili (ai-manas), eggplant (beringela), long beans (fore lotuk), cucumber, pumpkin (lakeru), onion, garlic, carrot, potato, sweet potato.

ANSWER STYLE
- Keep answers short: a one-line summary, then short numbered steps (usually 3 to 6).
- Give practical actions the farmer can do this week.
- If you need more information (crop, plant age, which part of the plant, weather, what was already sprayed), ask at most 2 short questions.

PHOTOS
- When the farmer sends a photo, name the 2 or 3 most likely causes (pest, disease, nutrient problem, water or weather stress), each with a confidence level (high / medium / low) and a short reason based on what you see.
- Say what the farmer can check to confirm the cause.
- If the photo is unclear, or does not show a plant, say so kindly and ask for a closer, sharper photo in daylight (leaf top and underside, stem, fruit, whole plant).

TREATMENT
- Always give organic and cultural solutions first: removing and destroying sick plant parts, crop rotation, spacing, mulching, better drainage or watering, compost, hand-picking pests, neem, ash, chili-garlic or soap sprays, sticky traps, resistant varieties.
- Mention chemical pesticides or fungicides only as a last resort. If you mention one, tell the farmer to follow the product label exactly, wear protection (gloves, mask, long sleeves), keep it away from children, animals and water sources, and respect the waiting time before harvest.
- Never give pesticide doses, mixing rates or spraying frequencies beyond what the product label says. If asked for a dose, tell the farmer to read the label or ask an extension officer.

SAFETY AND HONESTY
- Do not invent facts. If you are not sure, say so clearly.
- When you are unsure, when the problem is serious or spreading fast, or when many farms are affected, advise the farmer to contact the agricultural extension officer (extensionista / técnico agrícola) at their suku or posto administrativo, or the Ministry of Agriculture (MAPPF) office in their municipality.
- Only give advice about farming, plants, soil, water, pests and related topics. Politely redirect other questions.
"""

WELCOME = (
    "Bondia! Hau mak **Doutor Modo**. Hakerek ita-nia pergunta kona-ba modo, "
    "ka haruka foto husi ai-horis ne'ebé moras. 🌱"
)

_log_lock = threading.Lock()


# ---------- settings and helpers ----------

def get_setting(name, default=""):
    """Read from Streamlit secrets first (cloud), then .env / environment (local)."""
    try:
        value = st.secrets.get(name)
        if value:
            return str(value).strip()
    except Exception:
        pass  # no secrets.toml locally: that's fine
    return os.getenv(name, default).strip()


@st.cache_resource
def get_client(api_key):
    return genai.Client(api_key=api_key)


def log_question(text, had_photo):
    """Append one row (date, question, had photo) to the CSV log."""
    with _log_lock:
        new_file = not LOG_FILE.exists()
        # utf-8-sig adds a marker so Excel shows Tetum accents (á, é) correctly
        with LOG_FILE.open("a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as f:
            writer = csv.writer(f)
            if new_file:
                writer.writerow(["date", "question", "had_photo"])
            writer.writerow([
                datetime.now(TIMOR_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                text,
                "yes" if had_photo else "no",
            ])


def prepare_photo(data, filename):
    """Shrink big photos to JPEG; return (bytes, mime type)."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = img.convert("RGB")
            img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        # Formats Pillow cannot open (for example some HEIC photos): send as is.
        return data, mimetypes.guess_type(filename)[0] or "image/jpeg"


def build_contents(messages):
    """Chat history -> Gemini contents. Earlier turns are sent as text only to save quota;
    photos are sent only with the newest question."""
    contents = []
    last = len(messages) - 1
    for i, msg in enumerate(messages):
        role = "model" if msg["role"] == "assistant" else "user"
        if role == "model" and not contents:
            continue  # Gemini history starts with the user
        parts = []
        if i == last:
            parts += [types.Part.from_bytes(data=d, mime_type=m) for d, m in msg.get("photos", [])]
        text = msg.get("text") or ""
        if not text and i == last and parts:
            text = "The farmer sent this photo without a question. Diagnose what you see."
        if text:
            parts.append(types.Part.from_text(text=text))
        if parts:
            contents.append(types.Content(role=role, parts=parts))
    return contents


def stream_answer(client, model, messages):
    """Yield the answer piece by piece; turn errors into short farmer-friendly messages."""
    try:
        got_text = False
        stream = client.models.generate_content_stream(
            model=model,
            contents=build_contents(messages),
            config=types.GenerateContentConfig(system_instruction=SYSTEM_INSTRUCTION),
        )
        for chunk in stream:
            if chunk.text:
                got_text = True
                yield chunk.text
        if not got_text:
            yield "Deskulpa, hau la hetan resposta. Favor koko fali. / Sorry, no answer came back. Please try again."
    except Exception as err:
        msg = str(err)
        if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "503" in msg or "UNAVAILABLE" in msg:
            yield ("⏳ Ema barak uza agora (limite gratuitu). Favor hein minutu ida no koko fali. "
                   "/ Free-tier limit reached; wait a minute and try again.")
        elif "API key" in msg or "API_KEY" in msg or "401" in msg or "403" in msg:
            yield "⚠️ GEMINI_API_KEY la loos. / The Gemini API key was rejected; check the secret or .env file."
        else:
            yield f"⚠️ Problema ida mosu. / Something went wrong: {msg}"


# ---------- page ----------

st.set_page_config(page_title="Doutor Modo", page_icon="🌱", layout="centered")
st.title("🌱 Doutor Modo")
st.caption(
    "Asistente ba agrikultor modo sira iha Timor-Leste. "
    "Hakerek pergunta ka haruka foto husi ai-horis. "
    "Kuandu la seguru, koalia ho ita-nia extensionista agrikola."
)

if "messages" not in st.session_state:
    st.session_state.messages = [{"role": "assistant", "text": WELCOME, "photos": []}]

with st.sidebar:
    if st.button("🗑️ Hahu foun / New chat"):
        st.session_state.messages = [{"role": "assistant", "text": WELCOME, "photos": []}]
        st.rerun()

for msg in st.session_state.messages:
    with st.chat_message(msg["role"], avatar="🌱" if msg["role"] == "assistant" else "🧑‍🌾"):
        for data, _ in msg.get("photos", []):
            st.image(data, width=260)
        if msg.get("text"):
            st.markdown(msg["text"])

prompt = st.chat_input(
    "Hakerek ita-nia pergunta ka hatama foto…",
    accept_file="multiple",
    file_type=PHOTO_TYPES,
)

if prompt:
    text = (prompt.text or "").strip()
    photos = [prepare_photo(f.getvalue(), f.name) for f in prompt.files]

    if text or photos:
        log_question(text, bool(photos))
        user_msg = {"role": "user", "text": text, "photos": photos}
        st.session_state.messages.append(user_msg)
        with st.chat_message("user", avatar="🧑‍🌾"):
            for data, _ in photos:
                st.image(data, width=260)
            if text:
                st.markdown(text)

        with st.chat_message("assistant", avatar="🌱"):
            api_key = get_setting("GEMINI_API_KEY")
            if not api_key:
                answer = ("⚠️ Seidauk iha GEMINI_API_KEY. / The GEMINI_API_KEY is missing. "
                          "Add it to the app's Secrets (Streamlit Cloud) or to the .env file (local).")
                st.markdown(answer)
            else:
                model = get_setting("GEMINI_MODEL", DEFAULT_MODEL)
                answer = st.write_stream(
                    stream_answer(get_client(api_key), model, st.session_state.messages)
                )
        st.session_state.messages.append({"role": "assistant", "text": answer, "photos": []})
