# Lodge / Hotel Reception QVAC HTTP Server (`0 MB` on Guest Phones)

Run open-source models once on a reception or hub laptop so every guest phone
(iOS, Android, macOS, Windows, Linux) gets offline AI inference over local Wi-Fi
without installing any app or downloading weights onto their device.

## Quick Setup
1. Install `@qvac/cli` (Node 20+ required):
   ```bash
   npm install -g @qvac/cli
   ```
2. Start the server (downloads the model once on first boot, then runs 100% offline):
   ```bash
   ./scripts/qvac-hub/start_qvac_hub.sh
   ```
3. Verify locally:
   ```bash
   curl http://127.0.0.1:11435/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d '{"model":"concierge-local","messages":[{"role":"user","content":"Welcome our lodge guest in one sentence."}]}'
   ```
4. Expose over HTTPS on local Wi-Fi using Caddy (`Caddyfile.example`), then point
   the PWA reception config (`edgeAiProvider.ts::configureLanEndpoint("https://lodge-ai.local/v1")`)
   to this node.
