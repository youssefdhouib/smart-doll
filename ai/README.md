# AI work (Person B, optional LoRA)

Fine-tuning Qwen 2.5 0.5B with LoRA so the small model talks like a children's tutor.

| Folder | Content |
| --- | --- |
| `dataset/raw/` | Source texts (large files are not committed) |
| `dataset/scripts/` | Generate dialogues, clean them (reading level, max 60 tokens, no symbols) |
| `dataset/clean/` | Final training file (JSON, chat format) |
| `training/` | Colab notebook: LoRA r=16, alpha=32, export to GGUF Q4_K_M |
| `eval/` | Base vs fine-tuned comparison |
