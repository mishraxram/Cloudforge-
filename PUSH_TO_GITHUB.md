# GitHub par push karne ke steps (simple Hinglish guide)

Is chat se GitHub **direct connect nahi hota** (Arena me GitHub connector supported nahi hai),
aur yahan koi GitHub login/token bhi nahi hai. Token chat me **kabhi mat bhejna** — wo safe nahi hota.

Isliye project ko ready karke diya hai, 2 asan tarike hain:

## Tarika 1 — Website se upload (sabse asan, 2 minute)

1. `cloud-ai-launcher.zip` download karo (ye file tumhe di gayi hai).
2. GitHub.com par login karo → upar `+` → **New repository**.
3. Repo ka naam rakho, jaise: `cloud-ai-launcher`
4. Public ya Private choose karo → **Create repository**.
5. Ab repo ke page par **“uploading an existing file”** link par click karo.
6. Zip ko **extract (unzip)** karke andar ki saari files/folders select karke upload karo.
   - `src/`, `tests/`, `docs/`, `examples/`, `README.md`, `install.sh` — sab upload kar do.
   - `.git` folder upload nahi hoga website se — koi baat nahi, wo sirf local history hai.
7. **Commit changes** button dabao. Done — project GitHub par aa gaya.

## Tarika 2 — Apne computer se git push (agar git installed hai)

Zip ko extract karo, phir us folder me terminal kholo:

```bash
git init -b main
git config user.name "Tumhara Naam"
git config user.email "tumhara@email.com"
git add .
git commit -m "CloudAI Launcher MVP"
git remote add origin https://github.com/<TUMHARA_USERNAME>/cloud-ai-launcher.git
git push -u origin main
```

GitHub pehle khali repo bana lena (New repository), phir upar wali `remote add` line me apna username daalna.
Push karte time GitHub tumse login/token mangega — wo **apne computer par hi dena**, chat me nahi.

## Dhyaan do — ye files repo me nahi jayengi (safe hai)

`.gitignore` me ye daala hai, taaki galti se secret GitHub par na chale jaye:

- `secrets.json` — API keys wali file
- `config.json` / `mock-state.json` — tumhare local setup ki files
- `*.cloudai-backup-*` — agent config ke backup

Repo me koi real API key nahi hai — check karke commit kiya hai, sirf example/placeholder text hai.
