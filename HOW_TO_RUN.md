# Run OmegaBot
See the [README quick start](README.md#quick-start-windows-macos-or-linux).

Windows PowerShell:
```powershell
Copy-Item .env.example .env
docker compose up --build
```
Open http://localhost:13000 after the API reports healthy. Set a password and
random signing secret if you need local login protection. Keep the development
deployment loopback-only. The application executes simulated paper orders only.
