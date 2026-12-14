# 🌱 Doutor Modo

A vegetable farming assistant for Timor-Leste farmers. Farmers chat in Tetum (or their own language) and can send photos of sick plants. Answers come from the Google Gemini API (free tier, Flash model).

Built with Streamlit. The app is in `streamlit_app.py`.

## Run on your computer

1. Get a free Gemini API key at https://aistudio.google.com/apikey
2. Create a file named `.env` next to `streamlit_app.py` containing:

   ```
   GEMINI_API_KEY=your-key-here
   ```

3. Install and start:

   ```powershell
   py -m pip install -r requirements.txt
   py -m streamlit run streamlit_app.py
   ```

4. Open http://localhost:8501 in your browser.

## Deploy on Streamlit Community Cloud

1. Put `streamlit_app.py`, `requirements.txt`, `README.md` and `.gitignore` in a GitHub repository. Never upload `.env`.
2. At https://share.streamlit.io create an app from the repository, with `streamlit_app.py` as the main file.
3. In **Advanced settings → Secrets** (or later in the app's **Settings → Secrets**), add:

   ```toml
   GEMINI_API_KEY = "your-key-here"
   ```

## Question log

Each question is saved to `questions_log.csv` (date in Timor-Leste time, question text, had photo yes/no).
On Streamlit Community Cloud this file is lost whenever the app restarts or goes to sleep, so treat it as a short-term log only.
