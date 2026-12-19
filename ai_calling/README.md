# FirstGear AI Calling (Google Colab)

Standalone voice AI receptionist demo for **FirstGear (Pune)** designed to run on **Google Colab** (free T4 GPU or CPU) without slowing down or modifying the main Django app.

## What this demo does
1. **Answers caller questions** about FirstGear's 4 real courses, fees, timings (6 AM–8 PM), pickup, 3-hour cancel rule, and licence-document checklist.
2. **Handles voice end-to-end** inside a live web call UI (Gradio):
   - **Speech → Text:** `faster-whisper` (`small` model on GPU, `base` fallback on CPU)
   - **Brain (LLM):** Choice of **free local Hugging Face model** (`Qwen/Qwen2.5-1.5B-Instruct`) OR optional **Gemini API** key saved in Colab Secrets (`GEMINI_API_KEY`)
   - **Text → Speech:** `edge-tts` (`en-IN-NeerjaNeural` natural Indian-English voice)
3. **Captures structured callback leads** (`name`, `phone`, `course_code`, `preferred_time`, `wants_trial`, `reason`) matching FirstGear's `office` enquiry & callback fields and exports them to `captured_leads.json` / `captured_leads.csv`.
4. **Keeps safety rules intact:** Fictional `000` numbers only in demos, never asks for Aadhaar/DL/card numbers, and hands off real slot booking and payments to the human office team.

## Files in this folder
| File | Purpose |
| --- | --- |
| `firstgear_ai_calling_colab.ipynb` | Ready-to-run Google Colab notebook |
| `school_knowledge.py` | FirstGear course prices, rules, and structured lead schema |
| `prompt.txt` | Plain-text receptionist system prompt (easy to edit live) |
| `requirements.txt` | Python packages installed inside Colab |

## How to run on Google Colab (3 minutes)
1. Go to [Google Colab](https://colab.research.google.com/) and sign in.
2. Choose **File → Upload notebook** and upload `ai_calling/firstgear_ai_calling_colab.ipynb`.
3. (Recommended) Click **Runtime → Change runtime type → T4 GPU → Save**.
4. *(Optional, for smarter replies)* Open the **🔑 Secrets** icon in the left sidebar, add `GEMINI_API_KEY`, and turn on notebook access. If skipped, the notebook automatically runs the free local `Qwen2.5-1.5B-Instruct` model.
5. Click **Runtime → Run all**.
6. Wait for the last cell to print a **public `https://....gradio.live` URL** — open it on your laptop or phone, click the mic (or type a question), and talk to the FirstGear AI receptionist!

## Connecting captured leads back to FirstGear
When the call ends, the notebook saves `captured_leads.json` with fields matching `office/forms.py`:
- `name`
- `phone` (synthetic `000` demo format)
- `course_code` (`two`, `car`, `plus`, `refresh`)
- `preferred_time` (`Morning` or `Afternoon`)
- `has_ll` (`true` / `false`)
- `source` (`call`)
- `notes` (trial request / callback summary)

Staff can enter those captured leads into **Learners → Add offline enquiry** (`/office/`) on the main Django app. *(Live telephony webhooks like Twilio/Exotel are intentionally deferred until HTTPS hosting and consent policies are configured.)*
