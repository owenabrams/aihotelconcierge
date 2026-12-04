# QVAC VisionPsy2-850M Edge Sidecar (Optional Phase 4)

Run a privacy-preserving local Vision-Language Model server alongside the FastAPI backend or inside a hotel property LAN (using `llama.cpp` server + Apache-2.0 `qvac/VisionPsy2-850M-GGUF`).

## Quick Start

```bash
docker compose -f deployment/visionpsy2-sidecar/docker-compose.yml up -d
```

Once healthy at `http://127.0.0.1:8081/v1` (or your LAN/private service URL), configure it without touching code or redeploying:

1. Open **Admin Console -> Settings -> Runtime Infrastructure**.
2. Set **Edge Vision Sidecar URL** to `http://127.0.0.1:8081/v1` (or your private service URL).
3. If `LLAMA_ARG_API_KEY` is set on the container, paste the matching token into **Edge Vision Sidecar Credential (Write-Only)**.
4. Click **Save Runtime Settings**.

`app/adapters/decision_classifier.py::evaluate_image_decision` automatically routes photo verification and paper-card/ID checks to the local edge sidecar first and falls back cleanly to cloud Sage 2 or deterministic scoring if unavailable.
