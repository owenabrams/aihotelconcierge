# Landing creature generation

The landing wildlife media was generated with Google Vertex AI Veo and then prepared locally for web playback.

## Source generation

- Model: `veo-3.1-generate-001`
- Region: `us-central1`
- Generation resolution: 1080p
- Web delivery resolution: 960×540 for shoebill video and 720×406 for gorilla frames
- Frame rate: 24 fps
- Duration: 8 seconds per candidate
- Audio: disabled
- Pilot: three gorilla candidates and three shoebill candidates
- Approved pilot cap: USD 25
- Estimated generation charge: USD 19.20

The generation request ledger, operation identifiers, exact prompts, SHA-256 hashes, and acceptance records remain in the private build workspace. Credentials and project identifiers are not committed.

## Selected sources

- Gorilla: pilot candidate 2. Fifty ordered frames were sampled across the controlled turn.
- Shoebill: pilot candidate 3. The one-shot take contains stalking, hunting, a natural wing flap, a neck turn, and a final direct stare.

## Preparation

- The gorilla source was sampled to exactly 50 frames.
- Local IS-Net segmentation removed the neutral source background.
- Frames use transparent WebP at 720-pixel source width.
- The shoebill delivery uses VP9 WebM plus an H.264 MP4 Safari fallback, both without audio.
- The final WebP comes from the source sequence's last frame.

The application never calls Vertex AI at runtime. Generated media is decorative and does not represent documentary footage of a real event.
