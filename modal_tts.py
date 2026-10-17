"""Voce open source (Chatterbox Multilingual) su GPU a noleggio con Modal.

Setup una volta sola, dal tuo computer:
  python3 -m venv .venv && source .venv/bin/activate   # su Ubuntu/WSL
  pip install modal && modal setup
  modal volume create rassegna-voce
  modal volume put rassegna-voce la_mia_voce.wav /voce.wav   # 10-30 s di parlato pulito
  modal deploy modal_tts.py

Poi in config.yaml: tts.provider: chatterbox_modal
e nei Secrets di GitHub: MODAL_TOKEN_ID, MODAL_TOKEN_SECRET (da `modal token new`).

Prova rapida (misura anche i tempi):
  modal run modal_tts.py --text "Buongiorno Lia, ecco le notizie di oggi."
"""
from __future__ import annotations

import modal

APP_NAME = "rassegna-tts"
VOICE_PATH = "/voce/voce.wav"

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install("chatterbox-tts", "torchaudio")
)
app = modal.App(APP_NAME, image=image)
voice_vol = modal.Volume.from_name("rassegna-voce", create_if_missing=True)
cache_vol = modal.Volume.from_name("rassegna-hf-cache", create_if_missing=True)  # pesi del modello


@app.cls(gpu="T4", timeout=1800, scaledown_window=60,
         volumes={"/voce": voice_vol, "/root/.cache/huggingface": cache_vol})
class TTS:
    @modal.enter()
    def load(self):
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        self.model = ChatterboxMultilingualTTS.from_pretrained(device="cuda")

    @modal.method()
    def synthesize(self, chunks: list[str], language: str = "it",
                   exaggeration: float = 0.5, cfg_weight: float = 0.5) -> dict:
        """Genera l'audio blocco per blocco e restituisce un MP3 unico + statistiche."""
        import io
        import subprocess
        import time

        import torch
        import torchaudio as ta

        t0 = time.time()
        sr = self.model.sr
        pause = torch.zeros(1, int(sr * 0.35))           # breve pausa tra i blocchi
        parts = []
        for text in chunks:
            wav = self.model.generate(text, language_id=language, audio_prompt_path=VOICE_PATH,
                                      exaggeration=exaggeration, cfg_weight=cfg_weight)
            parts += [wav.cpu(), pause]
        audio = torch.cat(parts, dim=1)
        gen_s = time.time() - t0

        wav_buf = io.BytesIO()
        ta.save(wav_buf, audio, sr, format="wav")
        mp3 = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-b:a", "128k",
                              "-f", "mp3", "pipe:1"],
                             input=wav_buf.getvalue(), capture_output=True, check=True).stdout
        audio_s = audio.shape[1] / sr
        return {"mp3": mp3, "audio_seconds": round(audio_s, 1),
                "generation_seconds": round(gen_s, 1), "rtf": round(gen_s / audio_s, 2)}


@app.local_entrypoint()
def main(text: str = "Buongiorno Lia! Questa è una prova della mia voce per la rassegna stampa."):
    res = TTS().synthesize.remote([text])
    with open("prova_voce.mp3", "wb") as f:
        f.write(res["mp3"])
    print(f"audio {res['audio_seconds']} s, generato in {res['generation_seconds']} s "
          f"(RTF {res['rtf']}) -> prova_voce.mp3")
