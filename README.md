<p align="center">
  <img src="quest_studio/assets/logo.png" width="128" alt="Quest Studio" />
</p>
<p align="center">
  <em>~ Simple by default. Built for quests.</em>
</p>
<p align="center">
  A clean, tokenless desktop app for completing Discord quests on Windows and Linux
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-485A74?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Linux-GTK3%20%2F%20Wayland-96846A?style=flat-square" alt="Linux" />
  <img src="https://img.shields.io/badge/Auth-Tokenless-626868?style=flat-square" alt="Tokenless" />
  <img src="https://img.shields.io/badge/Support-Roblox%20%26%20Browsers-CE9A73?style=flat-square" alt="Roblox and Browsers" />
</p>

<p align="center">
  <a href="#download">Download</a>
  -
  <a href="#usage">Usage</a>
  -
  <a href="#themes">Themes</a>
</p>

---

<h2 id="download">
  <a href="https://git.io/typing-svg"><img src="https://readme-typing-svg.herokuapp.com?font=Lexend&weight=900&size=26&pause=1000&color=DCB789&width=420&height=40&lines=DOWNLOAD+%26+INSTALL" alt="Download & Install" /></a>
</h2>

### Windows (Recommended)

Download **`QuestStudio.exe`** directly from this repository (or the Releases page) and double-click to run — no Python setup needed.

### Linux / From Source

```bash
git clone https://github.com/Zorax-Dev/quest-completer.git
cd quest-completer
pip install -r requirements.txt
python3 main.py
```

> [!TIP]
> Keep your Discord Desktop client open before starting a game, browser, or Roblox experience so your quest progress tracks right away.

---

<h2 id="usage">
  <a href="https://git.io/typing-svg"><img src="https://readme-typing-svg.herokuapp.com?font=Lexend&weight=900&size=26&pause=1000&color=DCB789&width=420&height=40&lines=HOW+TO+USE" alt="How To Use" /></a>
</h2>

- Open **Discord Desktop** on your PC.
- Launch **Quest Studio** (`QuestStudio.exe` on Windows or `python3 main.py` on Linux).
- Pick what you want to run — **Firefox**, **Untitled Boxing Game** (Roblox), or search any game in **Catalog** — and click **Start**.
- Active quests stay running continuously until you click **Stop** or **Stop all**.

Want to open it in a browser or over LAN instead? Run:

```bash
python3 host_gui.py --port 8080
```

> [!NOTE]
> No Discord account token is ever asked for or stored — Quest Studio works locally alongside your open Discord client.

---

<h2 id="themes">
  <a href="https://git.io/typing-svg"><img src="https://readme-typing-svg.herokuapp.com?font=Lexend&weight=900&size=26&pause=1000&color=DCB789&width=420&height=40&lines=THEMES" alt="Themes" /></a>
</h2>

Switch themes anytime from the top bar or **Settings**:

| Theme | Palette |
|-------|---------|
| Stone Heart | Warm muted gray & gold (`#626868`, `#4D4E49`, `#96846A`, `#DCB789`) |
| Harmonious | Cozy espresso & terracotta (`#191715`, `#453C45`, `#CE9A73`, `#E8AF7D`) |
| INK | Deep slate & parchment (`#101511`, `#1E2528`, `#2B3A4C`, `#AEA488`) |
