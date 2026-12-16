# Training your own character voice (beginner guide)

Want a voice that nobody has uploaded yet? You can train one. Takes an
afternoon, costs nothing.

## 0 — Check first
Search in `ssp ui` → **Community voices** tab, or huggingface.co for
"<character> RVC" or "<character> piper". Famous characters usually already
exist — skip to step 4 if you find one.

**Piper vs RVC:** *Piper* voices are standalone TTS models (search/browse in
the app). *RVC* models are voice-converters — they take any voice and
re-timbre it; that's how character voices like Goku are usually made. This
guide makes an RVC model.

## 0.5 — Shortcut: `ssp train`

Have the audio on your PC? Skip manual slicing entirely:

```bash
ssp train MyVoice ~/clips/                  # validates, cleans, silence-slices, zips
# ...train in the Colab below (step 3)...
ssp train --finish MyVoice MyVoice.pth MyVoice.index   # installs + wires the model
```

## 1 — Collect audio (the only hard part)
**10–60 minutes of clean speech** by the character: anime episodes, game
dialogue, interviews, audiobooks. Only their voice — avoid songs, crowd
noise, long music beds. Quality over quantity.

## 2 — Clean it
Strip background music/noise with **UVR5** (Ultimate Vocal Remover — free,
runs on CPU). Applio slices the clips for you in the next step.

## 3 — Train with Applio
Use [Applio](https://github.com/IAHispano/Applio), the beginner-friendly RVC
trainer. Training needs an NVIDIA GPU, but their **free Google Colab
notebook** handles that:

1. Upload your cleaned clips to the dataset folder
2. Click Train (~30–60 min)
3. Audition the result against a held-out clip; retrain if it sounds robotic
4. Export `model.pth` (and the `.index` file if offered)

## 4 — Plug it into StrongSpeak
```bash
ssp rvc --pth yourmodel.pth
```
prints the exact steps to install the conversion server. CPU converts
speech in ~1s per message — training is the only GPU-hungry part.

## 5 — Dial it in
The Piper base voice stays underneath. Pick one near the character's pitch
(deep male → ryan/joe, female → amy), then tune **PITCH**: deep female
character from a male base ≈ −3 to −5; tall male ≈ +1 to +4. **NOISE_W** is
attitude. In `ssp ui` → Tuning, sliders update live.

## ⚖️ Be decent
Keep character/celebrity models for personal & fan projects. Don't
impersonate real people to deceive or scam, and respect voice actors — some
are actively issuing takedowns, so keep it private if unsure.
