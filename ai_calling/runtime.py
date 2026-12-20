"""Colab adapters. Optional engines fail independently of the offline receptionist."""
import asyncio
import base64
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor

from receptionist import FAQ, HANDOFF, PROMPT, draft, quick_reply, save, sensitive

MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite").strip() or "gemini-2.5-flash-lite"
VOICE = "en-IN-NeerjaNeural"


def load_stt():
    import torch
    from faster_whisper import WhisperModel
    options = [("cpu", "int8", "tiny.en")]
    if torch.cuda.is_available():
        options.insert(0, ("cuda", "float16", "base.en"))
    for device, precision, size in options:
        try:
            model = WhisperModel(size, device=device, compute_type=precision, cpu_threads=2)
            # Force the first decode here to catch mismatched CUDA libraries.
            import numpy as np
            list(model.transcribe(np.zeros(16000, dtype=np.float32), beam_size=1, language="en")[0])
            return model, size + " / " + device
        except Exception:
            continue
    raise RuntimeError("Speech recognition unavailable")


def load_local():
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    gpu = torch.cuda.is_available()
    name = "Qwen/Qwen2.5-0.5B-Instruct"
    tokenizer = AutoTokenizer.from_pretrained(name)
    model = AutoModelForCausalLM.from_pretrained(
        name, torch_dtype=torch.float16 if gpu else torch.float32
    ).to("cuda" if gpu else "cpu").eval()

    def generate(messages):
        prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
        with torch.inference_mode():
            result = model.generate(**inputs, max_new_tokens=64, do_sample=False,
                                    max_time=4, pad_token_id=tokenizer.eos_token_id)
        return tokenizer.decode(result[0][inputs.input_ids.shape[1]:], skip_special_tokens=True).strip()
    return generate


def flash(key, messages):
    import requests
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": PROMPT}]},
        "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                      "parts": [{"text": m["content"]}]} for m in messages[1:]],
        "generationConfig": {"maxOutputTokens": 180, "temperature": 0.2},
    }
    for attempt in range(2):
        try:
            response = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=(1, 2))
            if response.status_code not in (429, 500, 502, 503, 504):
                response.raise_for_status()
                parts = response.json()["candidates"][0]["content"]["parts"]
                return " ".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        except (requests.Timeout, requests.ConnectionError):
            pass
        if not attempt:
            time.sleep(.2)
    raise RuntimeError("Flash unavailable")


async def speak(text, chunks):
    import edge_tts
    async def stream():
        async for part in edge_tts.Communicate(text, VOICE).stream():
            if part["type"] == "audio":
                chunks.append(part["data"])
    for _ in range(2):
        try:
            await asyncio.wait_for(stream(), timeout=8)
            if chunks:
                return
        except Exception:
            if chunks:  # Never repeat audio already playing.
                raise
    raise RuntimeError("Speech unavailable")


class Receptionist:
    def __init__(self, key="", local=True):
        self.key = key
        self.pool = ThreadPoolExecutor(max_workers=5)
        self.stt = self.pool.submit(load_stt)
        self.local = self.pool.submit(load_local) if local else None
        self.cooldown = 0
        self.cache = {}
        self.voice_retry = 0
        self.history = []
        self.audio = []
        self.playback = None
        self.pool.submit(self.warm_voice)

    def warm_voice(self):
        for text in FAQ.values():
            chunks = []
            try:
                asyncio.run(speak(text, chunks))
            except Exception:
                continue
            self.cache[text] = chunks

    def status(self):
        def state(job, ready):
            if job is None:
                return "off"
            if not job.done():
                return "loading"
            return "unavailable" if job.exception() else ready(job.result())
        return {"mic": state(self.stt, lambda result: result[1]),
                "local": state(self.local, lambda _: "ready"),
                "cloud": "enabled" if self.key else "off", "cached": len(self.cache)}

    def answer(self, text):
        ready = quick_reply(text, self.history)
        if ready:
            return ready, "Local guide"
        messages = [{"role": "system", "content": PROMPT}] + self.history[-6:] + [
            {"role": "user", "content": text}]
        if self.key and time.monotonic() >= self.cooldown:
            try:
                reply = self.pool.submit(flash, self.key, messages).result(timeout=3.5)
                if reply and not sensitive(reply):
                    return reply[:600], "Gemini Flash Lite"
            except Exception:
                self.cooldown = time.monotonic() + 45
        if self.local and self.local.done():
            try:
                reply = self.pool.submit(self.local.result(), messages).result(timeout=5)
                if reply and not sensitive(reply):
                    return reply[:600], "Local Qwen"
            except Exception:
                pass
        return HANDOFF, "Office fallback"

    def turn(self, text, recording="", voice=True):
        start = time.monotonic()
        text = text.strip()[:600]
        if recording and not text:
            try:
                if len(recording) > 6_000_000:
                    raise ValueError()
                audio = io.BytesIO(base64.b64decode(recording, validate=True))
                model, _ = self.stt.result(timeout=8)
                def decode():
                    segments, _ = model.transcribe(audio, language="en", beam_size=1,
                        condition_on_previous_text=False, vad_filter=True,
                        vad_parameters={"min_silence_duration_ms": 350})
                    return " ".join(s.text.strip() for s in segments).strip()[:600]
                text = self.pool.submit(decode).result(timeout=10)
            except Exception:
                return {"error": "Could not transcribe. Try again or type your question."}
        if not text:
            return {"error": "No speech detected. Try speaking closer or type your question."}
        decoded = time.monotonic()
        reply, engine = self.answer(text)
        if sensitive(text):
            text = "[Private details omitted]"
        else:
            self.history.extend([{"role": "user", "content": text},
                                 {"role": "assistant", "content": reply}])
        self.audio = list(self.cache.get(reply, [])) if voice else []
        self.playback = None
        if voice and not self.audio and time.monotonic() >= self.voice_retry:
            target = self.audio
            self.playback = self.pool.submit(asyncio.run, speak(reply, target))
        return {"text": text, "reply": reply, "engine": engine, "fields": draft(self.history),
                "stt": round(decoded-start, 2), "answer": round(time.monotonic()-decoded, 2),
                **self.poll(0)}

    def poll(self, offset):
        job = self.playback
        done = job is None or job.done()
        if done and job and job.exception():
            self.voice_retry = time.monotonic() + 30
        parts = list(self.audio)[offset:]
        return {"data": base64.b64encode(b"".join(parts)).decode(), "offset": offset+len(parts),
                "done": done, "failed": bool(done and job and job.exception())}

    def reset(self):
        self.history = []
        self.audio = []
        self.playback = None
        return {}

    def export(self, fields):
        try:
            return {"count": save(fields)}
        except ValueError as error:
            return {"error": str(error)}
        except OSError:
            return {"error": "Could not save. Check the runtime disk."}


def launch(html, local=True):
    from google.colab import output, userdata
    from IPython.display import JSON, HTML, display
    key = os.environ.get("GEMINI_API_KEY", "")
    try:
        key = userdata.get("GEMINI_API_KEY") or key
    except Exception:
        pass
    app = Receptionist(key, local)
    def wrap(method):
        return lambda *args: JSON(method(*args))
    for name in ("turn", "poll", "status", "reset", "export"):
        output.register_callback("firstgear." + name, wrap(getattr(app, name)))
    display(HTML(html))
    return app
